"""From a request ID to its trace, its logs and the code, on the running stack.

Run by `make journeys`. Each run resets the shop, so everything in its data is lost.
"""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import asyncio
import json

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
            for _ in range(8):  # a new trace takes about half a minute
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
    for hidden in ("B001", "scenario", "8002", "/flags", "is_on"):
        assert hidden not in text, hidden
