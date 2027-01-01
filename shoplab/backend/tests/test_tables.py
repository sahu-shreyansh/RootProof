"""Rootproof's tables, against a real PostgreSQL (``make test`` starts it).

They use their own database, rootproof_test, on Rootproof's server.
"""

import json
import os
from pathlib import Path

import psycopg
import pytest
import yaml
from psycopg import errors
from psycopg.types.json import Jsonb

from rootproof.apps import cli
from rootproof.connectors import postgres

ROOT = Path(__file__).parents[3]
SERVER = os.environ.get("TEST_ROOTPROOF_SERVER", "localhost:5433")
ADMIN_PASSWORD = os.environ.get("ROOTPROOF_DB_PASSWORD", "rootproof-local")
APP_PASSWORD = os.environ.get("ROOTPROOF_APP_PASSWORD", "rootproof-app-local")
TEST_DB = "rootproof_test"
TABLES = [
    "actions",
    "cases",
    "challenges",
    "environment_scenarios",
    "events",
    "evidence",
    "hypotheses",
    "reports",
    "request_traces",
    "reviews",
    "saved_tests",
    "signals",
]
ROLES = ["lead", "evidence", "reproducer", "skeptic", "single"]
REFUSED = errors.InsufficientPrivilege


def admin_url(database: str = TEST_DB) -> str:
    return f"postgresql://rootproof_admin:{ADMIN_PASSWORD}@{SERVER}/{database}"


def app_url(database: str = TEST_DB) -> str:
    return f"postgresql://rootproof_app:{APP_PASSWORD}@{SERVER}/{database}"


def new_database(name: str) -> None:
    with psycopg.connect(admin_url("rootproof"), autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {name}")


@pytest.fixture(autouse=True)
def clean_state():
    """These tests don't use the shop, so this replaces the fixture that resets it."""


@pytest.fixture(scope="module")
def migrated():
    new_database(TEST_DB)
    postgres.migrate(admin_url(), APP_PASSWORD)


@pytest.fixture
def admin(migrated):
    with psycopg.connect(admin_url(), autocommit=True) as conn:
        conn.execute(f"TRUNCATE {', '.join(TABLES)}")
        yield conn


@pytest.fixture
def app(admin):
    """A connection as the user Rootproof runs as."""
    with psycopg.connect(app_url(), autocommit=True) as conn:
        yield conn


def insert(conn, table: str, **values) -> str:
    values = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in values.items()}
    columns = ", ".join(values)
    slots = ", ".join(["%s"] * len(values))
    query = f"INSERT INTO {table} ({columns}) VALUES ({slots}) RETURNING id"
    return conn.execute(query, list(values.values())).fetchone()[0]


# The fewest columns each table needs, besides tenant_id and case_id.
MINIMUM = {
    "signals": {"source": "form", "text": "It broke"},
    "events": {"kind": "tool_call"},
    "evidence": {"type": "log"},
    "hypotheses": {"statement": "The worker is down"},
    "actions": {
        "type": "draft_issue",
        "payload": {},
        "payload_hash": "h",
        "status": "draft",
        "idempotency_key": "k",
    },
    "reviews": {"reviewer": "rev", "verdict": "accept"},
    "reports": {"content": {}},
    "saved_tests": {"assertion": {}},
    "request_traces": {"request_id": "req_1", "trace_id": "t", "environment": "staging"},
}


def case(conn, tenant: str = "acme", **values) -> str:
    return insert(conn, "cases", tenant_id=tenant, door="complaint", **values)


def row(conn, table: str, case_id: str, tenant: str = "acme", **values) -> str:
    columns = MINIMUM.get(table, {}) | values
    return insert(conn, table, tenant_id=tenant, case_id=case_id, **columns)


def challenge(conn, case_id: str, hypothesis_id: str, tenant: str = "acme", **values) -> str:
    values = {"objections": "The log shows no error", "agent_role": "skeptic"} | values
    return insert(
        conn,
        "challenges",
        tenant_id=tenant,
        case_id=case_id,
        hypothesis_id=hypothesis_id,
        **values,
    )


def one(conn, query: str, *args):
    return conn.execute(query, args).fetchone()[0]


def answer(conn, challenge_id: str, text: str = "It does: see the trace") -> None:
    conn.execute(
        "UPDATE challenges SET answer = %s, answered_at = now() WHERE id = %s",
        (text, challenge_id),
    )


# Migrations


def schema(url: str) -> list[tuple]:
    with psycopg.connect(url) as conn:
        return conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default"
            " FROM information_schema.columns WHERE table_schema = 'public' ORDER BY 1, 2"
        ).fetchall()


def test_an_empty_database_gets_every_table_each_with_a_tenant():
    new_database("rootproof_test_empty")
    url = admin_url("rootproof_test_empty")

    applied = postgres.migrate(url, APP_PASSWORD)

    assert applied == [path.name for _, path in postgres.available()]
    columns = schema(url)
    tables = {c[0] for c in columns} - {"schema_migrations"}
    assert sorted(tables) == TABLES
    assert {c[0] for c in columns if c[1] == "tenant_id" and c[3] == "NO"} == tables


def test_a_second_run_has_nothing_to_do(admin):
    before = schema(admin_url())
    assert postgres.migrate(admin_url(), APP_PASSWORD) == []
    assert schema(admin_url()) == before


@pytest.mark.parametrize("version", range(len(postgres.available())))
def test_each_earlier_version_can_be_brought_up_to_date(migrated, version):
    name = f"rootproof_test_from_{version}"
    new_database(name)
    postgres.migrate(admin_url(name), APP_PASSWORD, up_to=version)

    applied = postgres.migrate(admin_url(name), APP_PASSWORD)

    assert len(applied) == len(postgres.available()) - version
    assert schema(admin_url(name)) == schema(admin_url())


def steps(tmp_path: Path, *statements: str) -> Path:
    for number, statement in enumerate(statements, 1):
        (tmp_path / f"{number:04}_step.sql").write_text(statement)
    return tmp_path


def test_only_the_missing_migrations_are_applied_and_data_stays(tmp_path):
    new_database("rootproof_test_steps")
    url = admin_url("rootproof_test_steps")
    directory = steps(tmp_path, "CREATE TABLE a (n int);", "ALTER TABLE a ADD m int;")
    postgres.migrate(url, APP_PASSWORD, directory, up_to=1)
    with psycopg.connect(url) as conn:
        conn.execute("INSERT INTO a VALUES (7)")

    assert postgres.migrate(url, APP_PASSWORD, directory) == ["0002_step.sql"]
    with psycopg.connect(url) as conn:
        assert conn.execute("SELECT n, m FROM a").fetchall() == [(7, None)]


def test_a_migration_that_fails_leaves_nothing_behind_and_runs_again(tmp_path):
    new_database("rootproof_test_broken")
    url = admin_url("rootproof_test_broken")
    steps(tmp_path, "CREATE TABLE a (n int);", "CREATE TABLE b (n int); SELECT 1/0;")

    with pytest.raises(errors.DivisionByZero):
        postgres.migrate(url, APP_PASSWORD, tmp_path)

    with psycopg.connect(url) as conn:
        assert one(conn, "SELECT to_regclass('b')") is None
        assert one(conn, "SELECT max(version) FROM schema_migrations") == 1
    steps(tmp_path, "CREATE TABLE a (n int);", "CREATE TABLE b (n int);")
    assert postgres.migrate(url, APP_PASSWORD, tmp_path) == ["0002_step.sql"]


def test_a_migration_that_cannot_be_recorded_is_undone(tmp_path):
    """The change and the record of it are one transaction."""
    new_database("rootproof_test_unrecorded")
    url = admin_url("rootproof_test_unrecorded")
    refuse_record = "ALTER TABLE schema_migrations ADD CHECK (version < 2);"
    steps(tmp_path, "SELECT 1;", f"CREATE TABLE b (n int); {refuse_record}")
    postgres.migrate(url, APP_PASSWORD, tmp_path, up_to=1)

    # The second step's own SQL succeeds; only writing its number fails.
    with pytest.raises(errors.CheckViolation):
        postgres.migrate(url, APP_PASSWORD, tmp_path)

    with psycopg.connect(url) as conn:
        assert one(conn, "SELECT to_regclass('b')") is None


def test_a_database_newer_than_the_code_is_refused(tmp_path):
    new_database("rootproof_test_newer")
    url = admin_url("rootproof_test_newer")
    postgres.migrate(url, APP_PASSWORD, steps(tmp_path, "SELECT 1;", "SELECT 2;"))
    (tmp_path / "0002_step.sql").unlink()

    with pytest.raises(postgres.MigrationError, match="newer"):
        postgres.migrate(url, APP_PASSWORD, tmp_path)


def test_a_gap_in_the_numbers_is_refused(tmp_path):
    (tmp_path / "0002_step.sql").write_text("SELECT 1;")
    with pytest.raises(postgres.MigrationError, match="numbered"):
        postgres.available(tmp_path)


def test_the_command_migrates_and_says_what_it_did(monkeypatch, capsys):
    new_database("rootproof_test_command")
    monkeypatch.setenv("ROOTPROOF_DATABASE_ADMIN_URL", admin_url("rootproof_test_command"))
    monkeypatch.setenv("ROOTPROOF_APP_PASSWORD", APP_PASSWORD)

    assert cli.main(["migrate"]) == 0
    assert "applied 0001_tables.sql" in capsys.readouterr().out
    assert cli.main(["migrate"]) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_the_command_says_what_it_needs(monkeypatch, capsys):
    monkeypatch.delenv("ROOTPROOF_DATABASE_ADMIN_URL", raising=False)
    monkeypatch.delenv("ROOTPROOF_APP_PASSWORD", raising=False)

    assert cli.main(["migrate"]) == 2
    assert "ROOTPROOF_DATABASE_ADMIN_URL" in capsys.readouterr().err


# Apart from ShopLab


def test_shoplabs_database_user_cannot_get_into_rootproofs_database(migrated):
    password = os.environ.get("POSTGRES_PASSWORD", "shoplab-local")
    for database in ("rootproof", TEST_DB):
        with pytest.raises(psycopg.OperationalError, match="authentication failed"):
            psycopg.connect(f"postgresql://shoplab:{password}@{SERVER}/{database}")


def test_nothing_of_shoplabs_is_told_where_rootproofs_database_is():
    shop = (ROOT / "shoplab/compose.yaml").read_text().lower()
    assert "rootproof" not in shop


def test_the_two_databases_are_on_separate_servers():
    services = yaml.safe_load((ROOT / "infra/compose.yaml").read_text())["services"]
    assert services["rootproof-postgres"]["volumes"] != services["postgres"]["volumes"]
    assert services["rootproof-postgres"]["ports"] == ["127.0.0.1:5433:5432"]
    assert services["rootproof-postgres"]["environment"]["POSTGRES_USER"] == "rootproof_admin"


def test_core_holds_no_sql_and_no_database_driver():
    for path in (ROOT / "rootproof/core").rglob("*.py"):
        source = path.read_text()
        assert "psycopg" not in source, path
        assert not any(word in source for word in ("SELECT ", "INSERT INTO", "UPDATE ")), path


# One tenant's rows never point at another's

CHILDREN = sorted(MINIMUM)


@pytest.mark.parametrize("table", CHILDREN)
def test_a_row_cannot_point_at_another_tenants_case(app, table):
    theirs = case(app, "globex")
    row(app, table, theirs, "globex")

    with pytest.raises(errors.ForeignKeyViolation):
        row(app, table, theirs, "acme")


def test_a_challenge_cannot_point_at_another_tenants_case(app):
    theirs = case(app, "globex")
    hypothesis = row(app, "hypotheses", theirs, "globex")

    with pytest.raises(errors.ForeignKeyViolation):
        challenge(app, theirs, hypothesis, "acme")


def test_a_case_cannot_be_a_duplicate_of_another_tenants(app):
    with pytest.raises(errors.ForeignKeyViolation):
        case(app, "acme", duplicate_of=case(app, "globex"))


@pytest.mark.parametrize("tenant", ["globex", "acme"], ids=["other-tenant", "same-tenant"])
def test_a_challenge_cannot_point_at_a_hypothesis_of_another_case(app, tenant):
    mine = case(app)
    theirs = row(app, "hypotheses", case(app, tenant), tenant)

    with pytest.raises(errors.ForeignKeyViolation):
        challenge(app, mine, theirs)


@pytest.mark.parametrize("tenant", ["globex", "acme"], ids=["other-tenant", "same-tenant"])
@pytest.mark.parametrize("place", ["hypothesis", "hypothesis-update", "challenge", "answer"])
def test_evidence_of_another_case_is_refused(app, tenant, place):
    mine = case(app)
    hypothesis = row(app, "hypotheses", mine)
    own = row(app, "evidence", mine)
    theirs = row(app, "evidence", case(app, tenant), tenant)
    existing = challenge(app, mine, hypothesis, evidence_ids=[own])
    ids = [own, theirs]

    with pytest.raises(errors.ForeignKeyViolation, match="evidence"):
        if place == "hypothesis":
            row(app, "hypotheses", mine, evidence_ids=ids)
        elif place == "hypothesis-update":
            app.execute("UPDATE hypotheses SET evidence_ids = %s", (ids,))
        elif place == "challenge":
            challenge(app, mine, hypothesis, evidence_ids=ids)
        else:
            app.execute(
                "UPDATE challenges SET answer = 'x', answered_at = now(),"
                " answer_evidence_ids = %s WHERE id = %s",
                (ids, existing),
            )


@pytest.mark.parametrize("tenant", ["globex", "acme"], ids=["other-tenant", "same-tenant"])
def test_findings_cannot_name_a_hypothesis_of_another_case(app, tenant):
    mine = case(app)
    theirs = row(app, "hypotheses", case(app, tenant), tenant)
    update = "UPDATE cases SET findings = %s WHERE id = %s"
    own = row(app, "hypotheses", mine)
    app.execute(update, (Jsonb({"staging": {"cause": "likely", "hypothesis_id": own}}), mine))

    with pytest.raises(errors.ForeignKeyViolation):
        findings = {"staging": {"cause": "likely", "hypothesis_id": theirs}}
        app.execute(update, (Jsonb(findings), mine))


@pytest.mark.parametrize("table", ["evidence", "hypotheses", "challenges", "cases"])
def test_a_row_cannot_be_moved_to_another_tenant(app, table):
    mine = case(app)
    challenge(app, mine, row(app, "hypotheses", mine))
    row(app, "evidence", mine)

    with pytest.raises(REFUSED):
        app.execute(f"UPDATE {table} SET tenant_id = 'globex'")


# Events, answers and what the normal user can't do


def test_an_event_records_each_role_or_none(app):
    mine = case(app)
    for role in [*ROLES, None]:
        event = row(app, "events", mine, agent_role=role)
        assert one(app, "SELECT agent_role FROM events WHERE id = %s", event) == role


@pytest.mark.parametrize(
    "statement",
    ["UPDATE events SET kind = 'other'", "DELETE FROM events", "TRUNCATE events"],
    ids=["update", "delete", "truncate"],
)
def test_events_can_only_be_added(app, statement):
    row(app, "events", case(app))
    with pytest.raises(REFUSED):
        app.execute(statement)
    assert one(app, "SELECT kind FROM events") == "tool_call"


@pytest.mark.parametrize("table", TABLES)
def test_the_normal_user_deletes_nothing(app, table):
    with pytest.raises(REFUSED):
        app.execute(f"DELETE FROM {table}")


def test_evidence_cannot_be_changed(app):
    row(app, "evidence", case(app))
    with pytest.raises(REFUSED):
        app.execute("UPDATE evidence SET summary = 'something else'")


def test_the_normal_user_cannot_touch_the_migration_record(app):
    with pytest.raises(REFUSED):
        app.execute("SELECT * FROM schema_migrations")


def answered(conn) -> str:
    mine = case(conn)
    challenge_id = challenge(conn, mine, row(conn, "hypotheses", mine))
    row(conn, "evidence", mine)
    answer(conn, challenge_id)
    return challenge_id


@pytest.mark.parametrize(
    "change",
    [
        "answer = 'a better one'",
        "answer = NULL, answered_at = NULL",
        "answered_at = now() + interval '1 hour'",
        "answer_evidence_ids = (SELECT array_agg(id) FROM evidence)",
    ],
    ids=["reworded", "removed", "redated", "evidence"],
)
@pytest.mark.parametrize("user", ["app", "admin"])
def test_an_answer_is_final(request, user, change):
    conn = request.getfixturevalue(user)
    challenge_id = answered(conn)

    with pytest.raises(errors.CheckViolation, match="final"):
        conn.execute(f"UPDATE challenges SET {change} WHERE id = %s", (challenge_id,))


@pytest.mark.parametrize("column", ["objections", "hypothesis_id", "agent_role", "created_at"])
def test_what_a_challenge_says_cannot_be_changed(app, column):
    answered(app)
    with pytest.raises(REFUSED):
        app.execute(f"UPDATE challenges SET {column} = {column}")


@pytest.mark.parametrize(
    "change",
    ["answer = 'x'", "answered_at = now()", "answer = '', answered_at = now()"],
    ids=["no-time", "no-text", "empty"],
)
def test_half_an_answer_is_refused(app, change):
    mine = case(app)
    challenge(app, mine, row(app, "hypotheses", mine))
    with pytest.raises(errors.CheckViolation):
        app.execute(f"UPDATE challenges SET {change}")


# Only the design's values


@pytest.mark.parametrize(
    ("table", "column", "values"),
    [
        ("cases", "door", ["complaint", "release", "alert", "ticket"]),
        (
            "cases",
            "workflow_status",
            [
                "new",
                "investigating",
                "awaiting_answer",
                "verifying",
                "reporting",
                "awaiting_review",
                "closed",
                "stopped",
            ],
        ),
        (
            "cases",
            "outcome",
            ["cause_verified", "likely_cause", "symptom_reproduced", "insufficient_evidence"],
        ),
        ("cases", "outcome_environment", ["staging", "production"]),
        (
            "evidence",
            "type",
            ["trace", "log", "code", "screenshot", "recording", "test_run", "commit"],
        ),
        ("evidence", "environment", ["staging", "production"]),
        ("hypotheses", "status", ["open", "supported", "verified", "ruled_out", "withdrawn"]),
        ("events", "agent_role", ROLES),
        ("challenges", "agent_role", ROLES),
        ("reviews", "verdict", ["accept", "edit", "reject"]),
        ("request_traces", "environment", ["staging", "production"]),
    ],
)
def test_a_limited_column_takes_the_designs_values_and_no_other(app, table, column, values):
    mine = case(app)
    hypothesis = row(app, "hypotheses", mine)

    def add(value):
        if table == "cases":
            insert(app, "cases", **{"tenant_id": "acme", "door": "complaint"} | {column: value})
        elif table == "challenges":
            challenge(app, mine, hypothesis, **{column: value})
        elif table == "request_traces":  # one row for each request of a case
            row(app, table, mine, request_id=f"req_{value}", **{column: value})
        else:
            row(app, table, mine, **{column: value})

    for value in values:
        add(value)
    with pytest.raises(errors.CheckViolation):
        add("something_else")


def test_a_challenge_needs_a_role(app):
    mine = case(app)
    with pytest.raises(errors.NotNullViolation):
        challenge(app, mine, row(app, "hypotheses", mine), agent_role=None)


@pytest.mark.parametrize(
    "findings",
    [
        {"qa": {}},
        {"staging": "reproduced"},
        {"staging": {"reproduction": "yes"}},
        {"staging": {"cause": "certain"}},
    ],
    ids=["environment", "shape", "reproduction", "cause"],
)
def test_findings_take_only_the_designs_values(app, findings):
    with pytest.raises(errors.CheckViolation):
        case(app, findings=findings)


@pytest.mark.parametrize(
    "suspect",
    [{"file": "a.py"}, {"file": "a.py", "function": "f", "line": 3}, {"service": "w", "file": "a"}],
    ids=["no-function", "line-number", "both-kinds"],
)
def test_a_suspect_is_a_function_or_a_service(app, suspect):
    mine = case(app)
    row(app, "hypotheses", mine, suspect={"file": "a.py", "function": "f"})
    row(app, "hypotheses", mine, suspect={"service": "worker"})

    with pytest.raises(errors.CheckViolation):
        row(app, "hypotheses", mine, suspect=suspect)


def test_an_idempotency_key_is_used_once_in_a_tenant(app):
    row(app, "actions", case(app))
    row(app, "actions", case(app, "globex"), "globex")
    with pytest.raises(errors.UniqueViolation):
        row(app, "actions", case(app))


# claim_changed_at


def test_claim_changed_at_moves_only_when_the_claim_changes(app):
    mine = case(app)
    hypothesis = row(app, "hypotheses", mine, claim_changed_at="2000-01-01T00:00:00Z")

    def changed_at():
        return one(app, "SELECT claim_changed_at FROM hypotheses WHERE id = %s", hypothesis)

    recorded = changed_at()
    assert recorded.year > 2000  # the database sets it, whatever the caller sends
    first = challenge(app, mine, hypothesis, created_at="2000-01-01T00:00:00Z")
    assert one(app, "SELECT created_at FROM challenges WHERE id = %s", first) > recorded

    app.execute("UPDATE hypotheses SET status = 'supported', alternatives = '[]'")
    assert changed_at() == recorded
    app.execute("UPDATE hypotheses SET statement = statement")
    assert changed_at() == recorded

    app.execute("UPDATE hypotheses SET statement = 'The provider timed out'")
    restated = changed_at()
    assert restated > one(app, "SELECT created_at FROM challenges WHERE id = %s", first)
    app.execute("UPDATE hypotheses SET suspect = %s", (Jsonb({"service": "worker"}),))
    assert changed_at() > restated

    with pytest.raises(REFUSED):
        app.execute("UPDATE hypotheses SET claim_changed_at = now()")


# The scenario is the answer

SCENARIO = {"flags": ["B999"], "stopped": []}


def set_scenario(conn, scenario: dict = SCENARIO, tenant: str = "acme") -> None:
    conn.execute(
        "INSERT INTO environment_scenarios (tenant_id, scenario) VALUES (%s, %s)"
        " ON CONFLICT (tenant_id) DO UPDATE SET scenario = %s",  # excluded.* would be a read
        (tenant, Jsonb(scenario), Jsonb(scenario)),
    )


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM cases",
        "SELECT scenario FROM cases",
        "SELECT id FROM cases WHERE scenario IS NOT NULL",
        "SELECT c FROM cases c",
        "UPDATE cases SET title = 'x' RETURNING *",
        "UPDATE cases SET scenario = NULL",
    ],
    ids=["all", "named", "filtered", "whole-row", "returning", "changed"],
)
def test_the_scenario_cannot_be_read_with_the_case(app, statement):
    set_scenario(app)
    case(app)
    with pytest.raises(REFUSED):
        app.execute(statement)


def test_the_scenario_is_read_on_purpose_and_only_by_its_tenant(app):
    set_scenario(app)
    mine = case(app)
    read = "SELECT case_scenario(%s, %s)"

    assert one(app, read, "acme", mine) == SCENARIO
    assert one(app, read, "globex", mine) is None
    assert json.dumps(app.execute("SELECT id, title FROM cases").fetchall()).count("B999") == 0


def test_a_new_case_copies_the_environments_scenario(app):
    set_scenario(app)
    set_scenario(app, {"flags": [], "stopped": ["worker"]}, "globex")
    mine = case(app)
    set_scenario(app, {"flags": [], "stopped": []})

    read = "SELECT case_scenario('acme', %s)"
    assert one(app, read, mine) == SCENARIO  # as it was when the case was made
    assert one(app, read, case(app)) == {"flags": [], "stopped": []}


def test_the_normal_user_cannot_set_a_cases_scenario(app):
    with pytest.raises(REFUSED):
        case(app, scenario=SCENARIO)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM environment_scenarios",
        "SELECT scenario FROM environment_scenarios",
        "SELECT tenant_id FROM environment_scenarios WHERE scenario IS NOT NULL",
        "UPDATE environment_scenarios SET scenario = scenario",
        "UPDATE environment_scenarios SET scenario = '{}' RETURNING scenario",
    ],
    ids=["all", "named", "filtered", "copied", "returning"],
)
def test_the_environments_scenario_can_be_set_and_not_read(app, statement):
    set_scenario(app)
    set_scenario(app)
    with pytest.raises(REFUSED):
        app.execute(statement)


# Filled in once


def test_an_empty_trace_id_is_filled_in(app):
    trace = row(app, "request_traces", case(app), trace_id=None)

    app.execute("UPDATE request_traces SET trace_id = 'abc' WHERE id = %s", (trace,))

    assert one(app, "SELECT trace_id FROM request_traces WHERE id = %s", trace) == "abc"


@pytest.mark.parametrize("value", ["'other'", "NULL"], ids=["changed", "emptied"])
@pytest.mark.parametrize("user", ["app", "admin"])
def test_a_filled_trace_id_is_never_changed(request, user, value):
    conn = request.getfixturevalue(user)
    row(conn, "request_traces", case(conn), trace_id="abc")

    with pytest.raises(errors.CheckViolation, match="filled in once"):
        conn.execute(f"UPDATE request_traces SET trace_id = {value}")


@pytest.mark.parametrize("value", ["", "  "], ids=["empty", "blank"])
def test_a_trace_id_is_not_filled_with_nothing(app, value):
    with pytest.raises(errors.CheckViolation):
        row(app, "request_traces", case(app), trace_id=value)


def test_evidence_keeps_its_content(app):
    content = {"lines": ["payment timed out"]}
    evidence = row(app, "evidence", case(app), content=content)

    assert one(app, "SELECT content FROM evidence WHERE id = %s", evidence) == content


# Nothing blank


BLANKS = ["", "   ", "\n\t "]
BLANK_IDS = ["empty", "spaces", "lines"]


@pytest.mark.parametrize("objections", BLANKS, ids=BLANK_IDS)
def test_a_challenge_needs_objections(app, objections):
    mine = case(app)
    hypothesis = row(app, "hypotheses", mine)

    with pytest.raises(errors.CheckViolation):
        challenge(app, mine, hypothesis, objections=objections)


@pytest.mark.parametrize("text", BLANKS, ids=BLANK_IDS)
def test_a_blank_answer_is_refused(app, text):
    mine = case(app)
    challenge_id = challenge(app, mine, row(app, "hypotheses", mine))

    with pytest.raises(errors.CheckViolation):
        answer(app, challenge_id, text)


@pytest.mark.parametrize(
    "suspect",
    [
        {"file": "", "function": "f"},
        {"file": "a.py", "function": "  "},
        {"file": 1, "function": "f"},
        {"file": "a.py", "function": None},
        {"file": "a.py", "function": ["f"]},
        {"service": ""},
        {"service": None},
        {"service": {"name": "worker"}},
    ],
    ids=[
        "empty-file",
        "blank-function",
        "number-file",
        "null-function",
        "list-function",
        "empty-service",
        "null-service",
        "object-service",
    ],
)
def test_a_suspects_names_are_text_that_is_not_empty(app, suspect):
    with pytest.raises(errors.CheckViolation):
        row(app, "hypotheses", case(app), suspect=suspect)


def test_a_case_is_not_a_duplicate_of_itself(app):
    mine = case(app)
    app.execute("UPDATE cases SET duplicate_of = %s WHERE id = %s", (case(app), mine))

    with pytest.raises(errors.CheckViolation):
        app.execute("UPDATE cases SET duplicate_of = id WHERE id = %s", (mine,))


def test_a_request_is_saved_once_for_a_case(app):
    mine = case(app)
    row(app, "request_traces", mine)
    row(app, "request_traces", case(app))  # another case may see the same request

    with pytest.raises(errors.UniqueViolation):
        row(app, "request_traces", mine)


def test_a_requests_run_is_not_blank_and_not_changed(app):
    mine = case(app)
    made = row(app, "request_traces", mine, run_id="ev_1")

    with pytest.raises(errors.CheckViolation):
        row(app, "request_traces", mine, request_id="req_2", run_id=" ")
    with pytest.raises(errors.InsufficientPrivilege):
        app.execute("UPDATE request_traces SET run_id = NULL WHERE id = %s", (made,))
