"""The second cause of an order that stays pending: the orders worker is down.

Two complaints with the same symptom each get their own cause, and the worker is always back
afterwards. Each run resets the shop, so everything in its data is lost.
"""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import asyncio
import os
import signal
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
from mcp import Client
from test_mcp_reproduce import (  # noqa: F401  (the fixtures)
    DB,
    admin_url,
    ask,
    database,
    investigate,
    server,
    store,
)

from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import Scenario
from rootproof.core.reproduce.assertions import Assertion
from rootproof.core.reproduce.runner import run_journey
from rootproof.journeys.shoplab import JOURNEYS

SYMPTOM = "I paid but my order still says Pending"
TIMEOUT = {"file": "shoplab/backend/shoplab/api/orders.py", "function": "checkout"}
WORKER = {"service": "worker"}
# How each complaint's failure is made to happen: what the reproducer would find.
SETUPS = {
    "payment timeout": (["B001"], [], "timeout", "payment_failed"),
    "worker down": ([], ["worker"], "succeed", "confirmed"),
}


def order_status(wait_s: float) -> str:
    """Buy something by hand, and say what becomes of the order within ``wait_s``."""
    httpx.put("http://localhost:8001/config", json={"mode": "succeed"}).raise_for_status()
    with httpx.Client(base_url="http://localhost:8000", timeout=20) as shop:
        account = {"email": f"{uuid.uuid4().hex}@shoplab.test", "password": "long-enough"}
        shop.post("/users", json=account | {"name": "Worker Check"}).raise_for_status()
        shop.put("/cart/items/p_mug", json={"quantity": 1}).raise_for_status()
        details = {"shipping_name": "Worker Check", "shipping_address": "12 Lake Road, Pune"}
        order = shop.post("/orders", json=details).raise_for_status().json()
        deadline = time.monotonic() + wait_s
        while order["status"] == "pending" and time.monotonic() < deadline:
            time.sleep(0.5)
            order = shop.get(f"/orders/{order['id']}").raise_for_status().json()
    return order["status"]


async def investigate_one(store, setup: str, suspect: dict) -> tuple[dict, list, dict, list]:
    flags, stopped, payment, expect = SETUPS[setup]
    store.set_scenario(flags, stopped)
    case_id = store.create_case("cli", SYMPTOM)
    store.set_scenario([], [])
    seen: list[str] = []
    async with Client(server()) as client:
        await investigate(client, case_id, seen)
        run = await ask(
            client, "journey_run", seen, journey="checkout", params={"payment": payment},
            assertion={"check": "order_status", "expect": expect, "fails_when": "pending",
                       "within_s": 30},
        )  # fmt: skip
        assert run["result"] == "fail", run
        telemetry = await ask(client, "traces_query", seen, request_id=run["request_ids"][-1])
        seen.append(str(telemetry))
        cause = await ask(
            client, "hypothesis_record", seen, statement="this is at fault", suspect=suspect,
            alternatives=[{"statement": "something else is", "note": "less likely"}],
            evidence_ids=run["evidence_ids"],
        )  # fmt: skip
        answer = await ask(
            client, "cause_verify", seen,
            hypothesis_id=cause["hypothesis_id"], test_id=run["test_id"],
        )  # fmt: skip
        results = []
        for run_id in answer["run_ids"]:
            kept = await ask(client, "evidence_get", seen, evidence_id=run_id)
            results.append(kept["untrusted"]["content"]["result"])
        case = await ask(client, "case_get", seen)
    return answer, results, case, seen


@pytest.mark.parametrize(
    ("setup", "suspect", "result", "results"),
    [
        ("payment timeout", TIMEOUT, "verified", ["fail", "pass", "fail"]),
        ("worker down", WORKER, "verified", ["fail", "pass", "fail"]),
        ("payment timeout", WORKER, "ruled_out", ["fail"]),
        ("worker down", TIMEOUT, "ruled_out", ["fail"]),
    ],
    ids=["timeout", "worker", "timeout-blamed-on-worker", "worker-blamed-on-timeout"],
)
def test_the_same_symptom_gets_its_own_cause(store, setup, suspect, result, results):
    answer, found, case, seen = asyncio.run(investigate_one(store, setup, suspect))

    assert answer["result"] == result, answer
    assert found[: len(results)] == results and set(found) <= {"fail", "pass"}
    assert case["findings"]["staging"]["cause"] == ("verified" if result == "verified" else "none")
    # Nothing that was returned or kept says that anything was stopped, or set up at all.
    with psycopg.connect(admin_url(DB)) as conn:
        for table in ("events", "evidence", "hypotheses"):
            query = f"SELECT t::text FROM {table} t WHERE case_id = %s"  # noqa: S608
            seen += [row[0] for row in conn.execute(query, (case["case_id"],))]
    text = "\n".join(seen).lower()
    for hidden in ("stopped", "scenario", "keeper", "s001", "b001", "control"):
        assert hidden not in text, hidden
    assert order_status(20) == "confirmed"


class Broken:
    """A browser that breaks in the middle of a run."""

    @contextmanager
    def session(self, device):
        raise RuntimeError("the browser broke")
        yield


def test_the_worker_is_back_after_a_run_that_fails():
    down = Scenario(stopped=frozenset({"worker"}))
    assertion = Assertion.parse(
        {"check": "order_status", "expect": "confirmed", "fails_when": "pending"}
    )
    result = run_journey(
        JOURNEYS["checkout"], ShopLabEnvironment(), Broken(), {}, assertion=assertion, scenario=down
    )
    assert (result.result, result.environment) == ("error", "staging")  # it got past the reset
    assert order_status(20) == "confirmed"


HOLD = """
import time
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import Scenario
with ShopLabEnvironment().run() as turn:
    turn.reset(Scenario(stopped=frozenset({"worker"})))
    print("down", flush=True)
    time.sleep(300)
"""


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
def test_the_worker_is_back_after_the_server_is_killed(how, tmp_path):
    (tmp_path / "hold.py").write_text(HOLD)
    holder = subprocess.Popen(
        [sys.executable, str(tmp_path / "hold.py")],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).parents[2],
        env=os.environ,
    )
    try:
        assert holder.stdout.readline() == "down\n"
        assert order_status(4) == "pending"  # it really is down
        holder.send_signal(how)
        holder.wait(timeout=10)
        time.sleep(32)  # the dead server's lock has to run out first: it lives 30 s
        assert order_status(10) == "confirmed"
    finally:
        holder.kill()
