"""A failed database call must not put a customer's name or address in any log or span."""

import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from conftest import SERVER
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

def save_details():
    with db.transaction() as conn:
        conn.execute({query})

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
    assert ", in save_details" in record["exception.stacktrace"]
    assert any(", in save_details" in e.get("exception.stacktrace", "") for e in result.events)
