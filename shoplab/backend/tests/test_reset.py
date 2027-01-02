"""The control service's reset: what goes back, what stops it, and what it leaves alone."""

import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
from conftest import flags_client, payments_http, run_worker, sign_in
from fastapi.testclient import TestClient
from rq import suspension
from shoplab.api.main import app as api_app
from shoplab.common import db, settings
from shoplab.common.queue import orders_queue
from shoplab.flags import control
from shoplab.flags.registry import FLAGS, Flag
from shoplab.payments import main as payments
from test_flag_leaks import run

from rootproof.connectors import postgres

TESTS = Path(__file__).parent


@pytest.fixture(autouse=True)
def payments_for_control(monkeypatch):
    monkeypatch.setattr(control, "_payments", lambda: payments_http.client)


def lock() -> str:
    taken = flags_client.post("/run-lock")
    assert taken.status_code == 201
    return taken.json()["token"]


def reset(token: str | None = None, **scenario) -> httpx.Response:
    own = token is None
    token = lock() if own else token
    response = flags_client.post("/reset", json={"token": token, "scenario": scenario})
    if own:
        flags_client.delete(f"/run-lock/{token}")
    return response


def fingerprint() -> dict[str, str]:
    return flags_client.get("/fingerprint").json()


def dirty(quantity: int = 2, confirm: bool = True) -> None:
    """Change everything a reset is meant to put back."""
    payments.reset_config()  # the last call may have left payments declining
    client = TestClient(api_app)
    body = {"email": f"new{quantity}@shoplab.test", "name": "New One", "password": "long-enough"}
    assert client.post("/users", json=body).status_code == 201
    client.put("/cart/items/p_mug", json={"quantity": quantity})
    details = {"shipping_name": "New One", "shipping_address": "12 Lake Road, Pune"}
    assert client.post("/orders", json=details).status_code == 201
    if confirm:
        run_worker()
    sign_in(client, "asha@shoplab.test")
    client.put("/cart/items/p_pen", json={"quantity": quantity})
    assert flags_client.put("/flags/B000", json={"enabled": True}).status_code == 200
    payments.set_config(payments.Config(mode="decline", delay_ms=quantity))


def test_two_resets_give_identical_data_whatever_happened_before():
    dirty(2)
    assert reset().status_code == 200
    first = fingerprint()
    dirty(3, confirm=False)  # leaves a job waiting, as when no worker is running
    assert fingerprint() != first
    assert reset().status_code == 200
    assert fingerprint() == first


def test_reset_puts_every_part_back():
    dirty()
    dirty(3, confirm=False)
    assert reset().status_code == 200

    with db.transaction() as conn:

        def count(table):
            return conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]

        assert [count(t) for t in ("users", "sessions", "orders", "cart_items", "emails")] == [
            3,
            0,
            0,
            0,
            0,
        ]
        mug = conn.execute("SELECT stock FROM products WHERE id = 'p_mug'").fetchone()
    assert mug["stock"] == 500
    assert orders_queue().count == 0
    assert orders_queue().connection.keys("rq:job:*") == []
    assert not any(f["enabled"] for f in flags_client.get("/flags").json())
    assert payments.config == payments.config_from_env()
    assert payments.charges == {}
    assert not suspension.is_suspended(orders_queue().connection)
    sign_in(TestClient(api_app), "nora@shoplab.test")


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE products SET stock = 499 WHERE id = 'p_mug'",
        "UPDATE users SET name = 'Someone' WHERE id = 'u_ben'",
        "INSERT INTO cart_items VALUES ('u_ben', 'p_pen', 1)",
    ],
    ids=["a-number", "a-name", "a-row"],
)
def test_the_fingerprint_notices_one_change(change):
    before = fingerprint()
    with db.transaction() as conn:
        conn.execute(change)
    assert fingerprint() != before


def test_reset_needs_the_run_lock():
    dirty()
    before = fingerprint()
    assert reset(token="not-the-holder").status_code == 409
    lock()
    assert reset(token="not-the-holder").status_code == 409
    assert fingerprint() == before


# Stopping a service. The keeper is the real one, running the real worker.


@contextmanager
def keeper(module: str = "shoplab.worker.main"):
    process = subprocess.Popen(
        [sys.executable, "-m", "shoplab.flags.keeper", "worker", module],
        env=os.environ | {"PYTHONPATH": str(TESTS)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        yield process
    finally:
        process.terminate()
        process.wait(20)


def until(true, what: str, seconds: float = 15) -> None:
    deadline = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < deadline, what
        time.sleep(0.05)


def state() -> str | None:
    return control.store().get(control.state_key("worker"))


def workers() -> list[str]:
    return orders_queue().connection.keys("shoplab:worker:alive:*")


def order() -> str:
    """Pay for an order, which then waits for the worker."""
    client = TestClient(api_app)
    sign_in(client, "asha@shoplab.test")
    client.put("/cart/items/p_mug", json={"quantity": 1})
    details = {"shipping_name": "Asha", "shipping_address": "12 Lake Road, Pune"}
    return client.post("/orders", json=details).json()["id"]


def status(order_id: str) -> str:
    with db.transaction() as conn:
        found = conn.execute("SELECT status FROM orders WHERE id = %s", (order_id,)).fetchone()
    return found["status"]


def test_a_reset_stops_the_scenarios_service_and_the_end_of_the_run_starts_it():
    with keeper() as process:
        until(lambda: state() == "running", "the worker did not start")
        token = lock()
        assert reset(token, stopped=["worker"]).status_code == 200
        assert workers() == []  # the real one, not only what is said of it
        left = order()
        time.sleep(1)
        assert status(left) == "pending"

        late = order()  # just before the end, when the keeper may not have seen it yet
        flags_client.delete(f"/run-lock/{token}")
        new = order()  # at once: the worker is not back yet, but will do this one
        until(lambda: status(new) == "confirmed", "the worker takes no jobs")
        # Nothing picks up the old one late, which would show that the worker was only away.
        assert (status(left), status(late)) == ("pending", "pending")
    # Nobody can tell from what it printed that it was away.
    assert not re.search("stop|keep|terminat|shut", process.stdout.read(), re.IGNORECASE)


def test_a_service_comes_back_when_the_run_that_stopped_it_dies(monkeypatch):
    monkeypatch.setattr(control, "LOCK_TTL_S", 2.0)
    with keeper():
        until(lambda: state() == "running", "the worker did not start")
        token = lock()
        assert reset(token, stopped=["worker"]).status_code == 200
        # It expires even if the run dies before it first renews the lock.
        assert 0 < control.store().pttl(control.stop_key("worker")) <= 2000
        for _ in range(6):  # longer than the lock lives, so renewing it keeps the service stopped
            time.sleep(0.5)
            assert flags_client.put(f"/run-lock/{token}").status_code == 204
        assert (state(), workers()) == ("stopped", [])
        left = order()
        time.sleep(1)
        # Nobody releases the lock.
        until(lambda: state() == "running" and workers(), "the worker did not come back", 10)
        new = order()
        until(lambda: status(new) == "confirmed", "the worker takes no jobs")
        assert status(left) == "pending"


def test_a_job_that_comes_once_the_stop_is_gone_is_never_dropped():
    order()
    control.drop_jobs("worker")
    assert orders_queue().count == 1
    control.store().set(control.stop_key("worker"), "a run")
    control.drop_jobs("worker")
    assert orders_queue().count == 0


def test_the_next_reset_of_the_same_run_starts_the_service_before_it_returns():
    with keeper():
        until(lambda: state() == "running", "the worker did not start")
        token = lock()
        for _ in range(2):
            assert reset(token, stopped=["worker"]).status_code == 200
            assert (state(), workers()) == ("stopped", [])
            assert reset(token).status_code == 200
            assert state() == "running" and len(workers()) == 1


def test_a_stop_is_part_of_the_fingerprint():
    with keeper():
        until(lambda: state() == "running", "the worker did not start")
        token = lock()
        reset(token)
        before = fingerprint()
        reset(token, stopped=["worker"])
        after = fingerprint()
    assert {part for part in before if before[part] != after[part]} == {"services"}


def test_a_service_that_ends_by_itself_ends_its_container():
    with keeper("no_such_service") as process:
        assert process.wait(15) != 0


@pytest.mark.parametrize(("service", "code"), [("payments", 422), ("worker", 503)])
def test_a_service_that_cannot_be_stopped_is_refused_before_anything_changes(service, code):
    dirty()
    before = fingerprint()
    response = reset(stopped=[service])  # and no keeper is running
    assert response.status_code == code
    assert service not in response.text
    assert fingerprint() == before


def flags_on() -> list[str]:
    return [f["id"] for f in flags_client.get("/flags").json() if f["enabled"]]


def test_reset_switches_on_the_scenarios_flags_and_no_others():
    dirty()  # leaves B000 on
    assert reset(flags=["B003", "B005"]).status_code == 200
    assert flags_on() == ["B003", "B005"]
    assert reset().status_code == 200
    assert flags_on() == []


@pytest.mark.parametrize("bad", ["B999", "B998"], ids=["unknown", "unplanted"])
def test_a_flag_that_cannot_be_on_is_refused_before_anything_changes(monkeypatch, bad):
    monkeypatch.setitem(FLAGS, "B998", Flag("B998", "not built yet", False))
    dirty()
    before = fingerprint()
    response = reset(flags=["B003", bad])
    assert response.status_code == 422
    assert bad not in response.text
    assert fingerprint() == before


def test_the_run_lock_has_one_holder_and_reset_keeps_it():
    token = lock()
    assert flags_client.post("/run-lock").status_code == 409
    assert reset(token).status_code == 200
    assert flags_client.put(f"/run-lock/{token}").status_code == 204
    assert flags_client.post("/run-lock").status_code == 409
    flags_client.delete("/run-lock/not-the-holder")
    assert flags_client.post("/run-lock").status_code == 409
    flags_client.delete(f"/run-lock/{token}")
    assert flags_client.post("/run-lock").status_code == 201


def test_a_lock_that_is_not_renewed_expires(monkeypatch):
    monkeypatch.setattr(control, "LOCK_TTL_S", 0.3)
    token = lock()
    time.sleep(0.6)
    assert flags_client.put(f"/run-lock/{token}").status_code == 409
    lock()


@contextmanager
def worker(seconds: float):
    """A real worker process, part of the way through a job that takes ``seconds``."""
    queue = orders_queue()
    queue.enqueue("slow_jobs.take", seconds)
    process = subprocess.Popen(
        [sys.executable, "-m", "shoplab.worker.main"],
        env=os.environ | {"PYTHONPATH": str(TESTS)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            if queue.connection.zcard("rq:wip:orders"):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("the worker did not start the job")
        yield process
    finally:
        process.kill()
        process.wait()


def test_reset_waits_for_a_running_job():
    with worker(8):  # longer than a heartbeat lasts, so it must be kept up during the job
        started = time.monotonic()
        assert reset().status_code == 200
        assert time.monotonic() - started > 6
        assert orders_queue().connection.keys("rq:job:*") == []


def test_reset_fails_and_changes_nothing_if_the_job_does_not_finish(monkeypatch):
    monkeypatch.setattr(control, "JOB_WAIT_S", 2)
    dirty()
    with worker(60):
        before = fingerprint()
        response = reset()
        assert response.status_code == 503
        assert "did not finish" in response.json()["detail"]
        assert fingerprint() == before
        assert not suspension.is_suspended(orders_queue().connection)


def test_reset_discards_the_job_of_a_killed_worker():
    with worker(60) as process:
        process.kill()
        process.wait()
        assert orders_queue().connection.zcard("rq:wip:orders") == 1  # still marked as started
        started = time.monotonic()
        assert reset().status_code == 200
        assert time.monotonic() - started < 12
    assert orders_queue().connection.keys("rq:job:*") == []
    assert orders_queue().connection.zcard("rq:wip:orders") == 0


def test_the_queue_resumes_when_a_reset_fails(monkeypatch):
    class Failing:
        def get(self, url):
            return httpx.Response(200, json=[], request=httpx.Request("GET", "http://x"))

        def post(self, url):
            raise httpx.ConnectError("payments went away")

        delete = post

    monkeypatch.setattr(control, "_payments", lambda: Failing())
    assert reset().status_code == 503
    assert not suspension.is_suspended(orders_queue().connection)


CONTROL_CALLS = """
import sys
sys.modules["httpx2"] = None  # as in conftest.py
from fastapi.testclient import TestClient
from shoplab.payments.main import app

client = TestClient(app)
client.put("/config", json={"mode": "decline"})
client.post("/config/reset")
client.get("/config/charges")
client.delete("/config/charges")
client.post("/charges", json={"order_id": "o_seen", "amount": 1})
"""


def test_setting_up_the_payment_provider_leaves_no_telemetry():
    result = run(CONTROL_CALLS)

    assert "/charges" in result.everything  # a real charge is traced and logged
    assert "/config" not in result.everything


@pytest.mark.parametrize("payment", ["succeed", "decline", "error", "timeout"])
def test_reset_can_set_the_payment_outcome(payment):
    token = lock()
    response = flags_client.post("/reset", json={"token": token, "payment": payment})
    assert response.status_code == 200
    assert response.json() == {
        "environment": settings.ENVIRONMENT,
        "app_version": settings.RELEASE_VERSION,
    }
    assert payments.config.mode == payment


def test_reset_refuses_an_unknown_payment_outcome():
    dirty()
    before = fingerprint()
    body = {"token": lock(), "payment": "free"}
    assert flags_client.post("/reset", json=body).status_code == 422
    assert fingerprint() == before


def rootproof_rows(conn) -> list:
    return conn.execute("SELECT id, tenant_id, title, created_at FROM cases ORDER BY id").fetchall()


def test_a_reset_leaves_rootproofs_database_alone():
    password = os.environ.get("ROOTPROOF_DB_PASSWORD", "rootproof-local")
    server = os.environ.get("TEST_ROOTPROOF_SERVER", "localhost:5433")
    url = f"postgresql://rootproof_admin:{password}@{server}/rootproof"
    postgres.migrate(url, os.environ.get("ROOTPROOF_APP_PASSWORD", "rootproof-app-local"))
    with psycopg.connect(url, autocommit=True) as conn:
        kept = conn.execute(
            "INSERT INTO cases (tenant_id, door, title) VALUES ('reset-test', 'complaint', 'kept')"
            " RETURNING id"
        ).fetchone()[0]
        try:
            before = rootproof_rows(conn)
            assert reset().status_code == 200
            assert rootproof_rows(conn) == before
        finally:
            conn.execute("DELETE FROM cases WHERE id = %s", (kept,))
