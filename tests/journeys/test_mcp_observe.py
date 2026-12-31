"""From a request ID to its trace, its logs and the code, on the running stack.

Run by `make journeys`. Each run resets the shop, so everything in its data is lost.
"""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import asyncio
import json
import time

import psycopg
from mcp import Client
from test_mcp_reproduce import (  # noqa: F401  (the fixtures)
    DB,
    FAILS,
    admin_url,
    ask,
    database,
    investigate,
    server,
    store,
)


def test_a_planted_failure_is_followed_from_its_request_to_its_logs(store):
    store.set_scenario(["B001"], [])
    case_id = store.create_case("cli", "My order stays pending")
    store.set_scenario([], [])

    async def follow() -> list:
        seen = []
        async with Client(server()) as client:
            await investigate(client, case_id, seen)
            run = await ask(client, "journey_run", seen, **FAILS)
            kept = await ask(client, "evidence_get", seen, evidence_id=run["run_id"])
            content = kept["untrusted"]["content"]
            [placed] = [r for r in content["requests"] if r["submitted_order"]]
            wanted = placed["request_id"]
            for _ in range(8):  # until it has arrived
                traces = await ask(client, "traces_query", seen, request_id=wanted)
                if traces["traces"]:
                    break
            logs = await ask(client, "logs_query", seen, request_id=wanted)

            spans = traces["traces"][0]["untrusted"]["spans"]
            assert [s for s in spans if s["status"] == "error"], spans
            said = [line["message"] for line in logs["logs"][0]["untrusted"]["lines"]]
            assert "payment timed out" in said, said
            cause = await ask(
                client,
                "hypothesis_record",
                seen,
                statement="the payment answer is lost",
                alternatives=[{"statement": "the queue is slow", "note": "nothing is queued"}],
                evidence_ids=traces["evidence_ids"] + logs["evidence_ids"],
            )
            assert cause["status"] == "supported", cause
            releases = await ask(client, "release_at", seen, time=spans[0]["start"])
            assert releases["versions"], releases
            code = await ask(client, "repo_locate", seen, route="POST /orders")
            assert [m["function"] for m in code["matches"]] == ["checkout"], code
        return seen

    seen = asyncio.run(follow())
    with psycopg.connect(admin_url(DB)) as conn:
        for table in ("events", "evidence", "request_traces"):
            seen += [row[0] for row in conn.execute(f"SELECT t::text FROM {table} t")]  # noqa: S608
    text = json.dumps(seen)
    for hidden in ("B001", "scenario", ":8002", "/flags", "is_on"):
        assert hidden not in text, hidden


def test_a_journey_run_by_hand_never_passes_for_the_reporters(store):
    """Nothing records its requests, and it signs in as the account that complains."""
    from rootproof.connectors.playwright_browser import PlaywrightBrowser
    from rootproof.connectors.shoplab_environment import ShopLabEnvironment
    from rootproof.connectors.tempo_loki import TempoLoki
    from rootproof.core.reproduce.assertions import Assertion
    from rootproof.core.reproduce.runner import run_journey
    from rootproof.core.reproduce.testbed import Testbed
    from rootproof.journeys.shoplab import JOURNEYS

    testbed = Testbed(JOURNEYS, ShopLabEnvironment(), PlaywrightBrowser())
    result = run_journey(
        testbed.journeys["checkout"],
        testbed.environment,
        testbed.browser,
        params={"payment": "succeed"},
        assertion=Assertion("order_status", expect="confirmed", fails_when="pending"),
    )
    [placed] = [r for r in result.requests if r["submitted_order"]]
    wanted = placed["request_id"]
    for _ in range(90):  # or "not found" would only mean "not arrived"
        if TempoLoki().find_traces(request_ids=[wanted]):
            break
        time.sleep(1)
    assert TempoLoki().find_traces(request_ids=[wanted])
    case_id = store.create_case("cli", "My order stays pending", reporter="u_asha")

    async def ask_for_it() -> list:
        async with Client(server()) as client:
            seen = []
            await investigate(client, case_id, seen)
            return [
                await ask(client, "traces_query", seen, request_id=wanted),
                await ask(client, "traces_query", seen, order_id=result.order_id),
            ]

    for answer in asyncio.run(ask_for_it()):
        assert answer.get("code") == "not_found", answer
