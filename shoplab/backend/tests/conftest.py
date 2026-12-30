"""Tests run against real PostgreSQL and Redis (``make test`` starts both).

They use their own database, shoplab_test, and Redis database 15, so they never touch the
running shop. The payment provider and flag service are the real apps, called in-process.
"""

import os
import sys

TEST_DB = "shoplab_test"
SERVER = os.environ.get("TEST_DATABASE_SERVER", "postgresql://shoplab:shoplab-local@localhost:5432")
os.environ["DATABASE_URL"] = f"{SERVER}/{TEST_DB}"
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ["RELEASE_VERSION"] = "test-release"
os.environ["PAYMENT_TIMEOUT_S"] = "0.3"
os.environ.pop("OTEL_EXPORTER_OTLP_ENDPOINT", None)

import httpx  # noqa: E402
import psycopg  # noqa: E402
import pytest  # noqa: E402

# Starlette's test client uses httpx2 whenever it is installed, and Rootproof's MCP library brings
# it in. The shop uses httpx, and would not catch httpx2's errors, so hide it for this one import.
sys.modules["httpx2"] = None
import starlette.testclient  # noqa: E402, F401

del sys.modules["httpx2"]

from fastapi.testclient import TestClient  # noqa: E402
from rq import SimpleWorker  # noqa: E402
from rq.serializers import JSONSerializer  # noqa: E402
from shoplab.api.main import app as api_app  # noqa: E402
from shoplab.common import db, flags, payments_client, seed  # noqa: E402
from shoplab.common.queue import orders_queue  # noqa: E402
from shoplab.flags.main import app as flags_app  # noqa: E402
from shoplab.payments import main as payments  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    with psycopg.connect(f"{SERVER}/shoplab", autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")


@pytest.fixture(autouse=True)
def clean_state(database, monkeypatch):
    with db.transaction() as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        seed.create_and_fill(conn)
    orders_queue().connection.flushdb()
    payments.charges.clear()
    payments.reset_config()
    monkeypatch.setattr(flags, "_client", lambda: flags_client)
    monkeypatch.setattr(payments_client, "_client", lambda: payments_http)


flags_client = TestClient(flags_app)


class PaymentsWithTimeout:
    """The payments app, with the client-side timeout that TestClient doesn't enforce."""

    def __init__(self) -> None:
        self.client = TestClient(payments.app)

    def post(self, url: str, **kwargs) -> httpx.Response:
        if url == "/charges" and payments.config.mode == "timeout":
            raise httpx.ReadTimeout("timed out")
        return self.client.post(url, **kwargs)


payments_http = PaymentsWithTimeout()


@pytest.fixture
def api() -> TestClient:
    return TestClient(api_app)


@pytest.fixture
def asha(api: TestClient) -> TestClient:
    """A client signed in as a seeded user."""
    sign_in(api, "asha@shoplab.test")
    return api


def sign_in(client: TestClient, email: str) -> None:
    body = {"email": email, "password": seed.SEED_PASSWORD}
    assert client.post("/sessions", json=body).status_code == 200


def run_worker() -> None:
    queue = orders_queue()
    SimpleWorker([queue], connection=queue.connection, serializer=JSONSerializer).work(burst=True)
