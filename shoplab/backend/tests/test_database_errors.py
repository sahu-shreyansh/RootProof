"""A failed database call must not put a customer's name or address in any log or span."""

import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from conftest import SERVER, flags_client
from test_flag_leaks import run

ROOT = Path(__file__).parents[3]
# Made up. Two apostrophes, so that quoting goes wrong in more than one way.
NAME, ADDRESS = "D'Arcy O'Brien", "7 Quartz Lane"
SECRETS = ("Arcy", "Brien", "Quartz")

# The name and address pasted into the SQL, and passed beside it: the database quotes both.
QUERIES = {
    "in-the-sql": f"\"SELECT * FROM users WHERE name = '{NAME}' AND email = '{ADDRESS}'\"",
    "as-a-parameter": f'"SELECT %s::int", ["{NAME}, {ADDRESS}"]',
}

SCRIPT = """
from fastapi.testclient import TestClient
from shoplab.api.main import app
from shoplab.common import db

# The function that fails is not the one that opens the transaction.
def look_up(conn):
    conn.execute({query})

def save_details():
    with db.transaction() as conn:
        look_up(conn)

app.get("/broken")(lambda: save_details())
print("status", TestClient(app).get("/broken").status_code)
"""


def database_log(since: str) -> str:
    """What the PostgreSQL server has written since then, up to a line we make it write."""
    with psycopg.connect(f"{SERVER}/shoplab", autocommit=True) as conn:
        conn.execute("CHECKPOINT")
    command = ["docker", "compose", "logs", "--no-log-prefix", "--since", since, "postgres"]
    for _ in range(20):
        log = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout
        if "checkpoint complete" in log:
            return log
        time.sleep(0.25)
    raise AssertionError("the database log could not be read")


@pytest.mark.parametrize("query", QUERIES.values(), ids=QUERIES)
def test_a_failed_query_leaks_no_personal_data(query):
    since = datetime.now(UTC).isoformat()
    result = run(SCRIPT.format(query=query))
    database = database_log(since)

    assert "status 500" in result.stdout
    for secret in SECRETS:
        assert secret not in result.everything, f"{secret!r} left the service"
        assert secret not in database, f"{secret!r} is in the database log"

    # The failure can still be found, down to the function that failed.
    record = next(r for r in result.logs if r["body"] == "unhandled error")
    assert record["exception.type"] == "DatabaseError"
    assert "SQLSTATE " in record["exception.message"]
    for function in ("save_details", "look_up"):
        assert f", in {function}" in record["exception.stacktrace"]
        assert any(f", in {function}" in e.get("exception.stacktrace", "") for e in result.events)


# A real checkout, with the flags and payment provider called in the process itself.
ORDER = f"""
from fastapi.testclient import TestClient
from shoplab.api.main import app
from shoplab.common import flags
from shoplab.flags.main import app as flags_app

flag_service = TestClient(flags_app)
flags._client = lambda: flag_service
client = TestClient(app)
client.post("/sessions", json={{"email": "asha@shoplab.test", "password": "shoplab-demo"}})
client.put("/cart/items/p_mug", json={{"quantity": 1}})
details = {{"shipping_name": "{NAME}", "shipping_address": "{ADDRESS}"}}
print("status", client.post("/orders", json=details).status_code)
"""


def test_a_failed_order_leaks_no_personal_data():
    assert flags_client.put("/flags/B005", json={"enabled": True}).status_code == 200
    since = datetime.now(UTC).isoformat()
    result = run(ORDER)
    database = database_log(since)

    assert "status 500" in result.stdout
    for secret in SECRETS:
        assert secret not in result.everything, f"{secret!r} left the service"
        assert secret not in database, f"{secret!r} is in the database log"
    assert "INSERT INTO orders" in result.everything  # the statement is there, cut short
    record = next(r for r in result.logs if r["body"] == "unhandled error")
    assert record["exception.type"] == "DatabaseError"
    assert ", in _place" in record["exception.stacktrace"]
    assert any(", in _place" in e.get("exception.stacktrace", "") for e in result.events)
