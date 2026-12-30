"""Reproducing a planted failure through MCP, on the running stack. Run by `make journeys`.

The agent here is a real MCP client. Each run resets the shop, so everything in its data is lost.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import psycopg
import pytest
from mcp import Client, StdioServerParameters

from rootproof.connectors import postgres
from rootproof.connectors.postgres.store import PostgresCaseStore
from rootproof.core.masking import Masker

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "shoplab/backend/tests"))
from test_tables import APP_PASSWORD, admin_url, app_url, new_database  # noqa: E402

DB = "rootproof_test_journeys"
FAILS = {
    "journey": "checkout",
    "params": {"payment": "timeout"},
    "assertion": {"check": "order_status", "expect": "payment_failed", "fails_when": "pending"},
}
READING = {
    "page": "/checkout",
    "user_goal": "pay",
    "last_action": "tap Place order",
    "visible_error": "order stays pending",
    "device": "desktop",
    "ids": {},
    "time_window": [],
}


@pytest.fixture(scope="module")
def database():
    new_database(DB)
    postgres.migrate(admin_url(DB), APP_PASSWORD)


@pytest.fixture
def store(database):
    return PostgresCaseStore(app_url(DB), "acme", Masker())


def server() -> StdioServerParameters:
    env = {"ROOTPROOF_DATABASE_URL": app_url(DB), "ROOTPROOF_TENANT": "acme"}
    args = ["-m", "rootproof.apps.cli", "mcp"]
    return StdioServerParameters(command=sys.executable, args=args, env=env, cwd=str(ROOT))


async def ask(client: Client, name: str, seen: list, **arguments) -> dict:
    result = await client.call_tool(name, {"agent_role": "reproducer"} | arguments)
    seen.append(result.content[0].text)
    return json.loads(result.content[0].text)


async def investigate(client: Client, case_id: str, seen: list) -> None:
    await ask(client, "case_open", seen, case_id=case_id)
    await ask(client, "case_set_hypothesis", seen, **READING)


def test_a_planted_failure_is_reproduced_and_the_scenario_never_seen(store):
    store.set_scenario(["B001"], [])
    planted = store.create_case("cli", "My order stays pending")
    store.set_scenario([], [])
    clean = store.create_case("cli", "My order stays pending")

    async def reproduce(case_id: str) -> tuple[dict, dict, list]:
        seen = []
        async with Client(server()) as client:
            await investigate(client, case_id, seen)
            await ask(client, "journey_list", seen)
            run = await ask(client, "journey_run", seen, **FAILS)
            await ask(client, "evidence_get", seen, evidence_id=run["run_id"])
            case = await ask(client, "case_get", seen)
            return run, case["findings"]["staging"], seen

    run, found, seen = asyncio.run(reproduce(planted))
    assert (run["result"], found["reproduction"]) == ("fail", "reproduced"), run
    with psycopg.connect(admin_url(DB)) as conn:
        for table in ("events", "evidence", "saved_tests"):
            seen += [row[0] for row in conn.execute(f"SELECT t::text FROM {table} t")]  # noqa: S608
    assert "B001" not in "\n".join(seen) and "scenario" not in "\n".join(seen)

    run, found, _ = asyncio.run(reproduce(clean))
    assert (run["result"], found["reproduction"]) == ("pass", "not_reproduced"), run


def test_stopping_a_case_ends_its_run_and_the_shop_is_free_again(store):
    store.set_scenario(["B001"], [])  # the order then stays pending, and the run waits for it
    stopped = store.create_case("cli", "It broke")
    store.set_scenario([], [])
    after = store.create_case("cli", "It broke")

    async def run() -> tuple[dict, dict]:
        async with Client(server()) as first, Client(server()) as second:
            seen = []
            await investigate(first, stopped, seen)
            await investigate(second, after, seen)

            when = []

            async def stop(progress, total, message) -> None:
                if message == "place the order":  # the run then waits 60 s for the order
                    store.stop(stopped)
                    when.append(time.monotonic())

            arguments = FAILS | {"agent_role": "reproducer"}
            ended = await first.call_tool("journey_run", arguments, progress_callback=stop)
            assert time.monotonic() - when[0] < 40  # it did not sit out the wait
            next_run = await ask(second, "journey_run", seen, **FAILS)
            return json.loads(ended.content[0].text), next_run

    ended, next_run = asyncio.run(run())

    assert ended["code"] == "stopped"
    assert next_run["result"] == "pass", next_run
    with psycopg.connect(admin_url(DB)) as conn:
        kept = conn.execute("SELECT count(*) FROM evidence WHERE case_id = %s", (stopped,))
        assert kept.fetchone() == (0,)
