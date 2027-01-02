"""Cases in Rootproof's PostgreSQL database.

Every query names the tenant, and every free text is masked here, on its way in. Nothing else
inserts evidence, so no tool can store it unmasked.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from rootproof.connectors.case_store import StoreFailure
from rootproof.connectors.test_environment import Scenario
from rootproof.core.masking import clean

_OWNED = {
    "evidence": "evidence",
    "hypothesis": "hypotheses",
    "challenge": "challenges",
    "test": "saved_tests",
}
_ELAPSED = (
    "extract(epoch FROM clock_timestamp() - (budget ->> 'started_at')::timestamptz)::float"
    " - (budget ->> 'waited_s')::float AS elapsed_s"
)


def _spent(budget: dict, elapsed_s: float) -> bool:
    limits = budget["limits"]
    return (
        budget["used"]["tool_calls"] >= limits["tool_calls"] or elapsed_s >= limits["minutes"] * 60
    )


# The columns of a hypothesis that may be written. Those in the second set are JSON.
_WRITTEN = ("statement", "suspect", "evidence_ids", "alternatives", "status", "withdrawn_reason")
_WRITTEN += ("verification",)
_JSON = ("suspect", "alternatives", "verification")

# Locks that last as long as the connection that took them, so a server that dies lets them go.
_ONE_VERIFICATION = (0x52500001, 0)  # one at a time, whatever the case
_CASE_VERIFYING = 0x52500002


# Telemetry counts if its request is a failed run's of this case, or the reporter's own, confirmed.
# A request that any test run made is never the reporter's.
_FACTS = """
SELECT e.id, e.type, e.environment, e.app_version, e.content ->> 'result' AS result,
    e.content ->> 'test_id' AS test_id,
    e.type IN ('trace', 'log') AND CASE
        WHEN EXISTS (SELECT 1 FROM request_traces r WHERE r.tenant_id = e.tenant_id
                     AND r.request_id = e.request_id AND r.run_id IS NOT NULL)
        THEN EXISTS (SELECT 1 FROM request_traces r JOIN evidence run
                         ON run.tenant_id = r.tenant_id AND run.case_id = r.case_id
                         AND run.id = r.run_id
                     WHERE r.tenant_id = e.tenant_id AND r.case_id = e.case_id
                     AND r.request_id = e.request_id AND run.content ->> 'result' = 'fail')
        ELSE EXISTS (SELECT 1 FROM request_traces r JOIN cases c
                         ON c.tenant_id = r.tenant_id AND c.id = r.case_id
                     WHERE r.tenant_id = e.tenant_id AND r.case_id = e.case_id
                     AND r.request_id = e.request_id AND r.user_id = c.reporter_user_id)
    END AS qualifies
FROM evidence e WHERE e.tenant_id = %s AND e.case_id = %s ORDER BY e.captured_at, e.id
"""


class _Locked:
    def __init__(self, store: "PostgresCaseStore", conn, case_id: str, row: dict) -> None:
        self._store, self._conn, self._case = store, conn, (store.tenant, case_id)
        self.status = row["workflow_status"]
        self.spent = _spent(row["budget"], row["elapsed_s"])
        self.steps_left = (
            row["budget"]["limits"]["browser_steps"] - row["budget"]["used"]["browser_steps"]
        )

    @property
    def attempts_left(self) -> int:
        budget = self._conn.execute(
            "SELECT budget FROM cases WHERE tenant_id = %s AND id = %s", self._case
        ).fetchone()["budget"]
        return budget["limits"]["verify_attempts"] - budget["used"]["verify_attempts"]

    def count_attempt(self) -> None:
        self._conn.execute(
            "UPDATE cases SET budget = jsonb_set(budget, '{used,verify_attempts}',"
            " to_jsonb((budget #>> '{used,verify_attempts}')::int + 1))"
            " WHERE tenant_id = %s AND id = %s",
            self._case,
        )

    def saved_test(self, test_id: str) -> dict[str, Any]:
        return self._conn.execute(
            "SELECT id, journey, params, assertion FROM saved_tests"
            " WHERE tenant_id = %s AND case_id = %s AND id = %s",
            (*self._case, test_id),
        ).fetchone()

    def challenges(self) -> list[dict[str, Any]]:
        """Each with whether it was made since its cause's claim last changed."""
        return self._conn.execute(
            "SELECT c.id AS challenge_id, c.hypothesis_id, c.objections, c.evidence_ids,"
            " c.agent_role, c.answer, c.answer_evidence_ids, c.answer IS NOT NULL AS answered,"
            " c.created_at > h.claim_changed_at AS counts"
            " FROM challenges c JOIN hypotheses h"
            " ON (h.tenant_id, h.case_id, h.id) = (c.tenant_id, c.case_id, c.hypothesis_id)"
            " WHERE c.tenant_id = %s AND c.case_id = %s ORDER BY c.created_at, c.id",
            self._case,
        ).fetchall()

    def add_challenge(
        self, hypothesis_id: str, objections: str, evidence_ids: list[str], role: str
    ) -> str:
        return self._conn.execute(
            "INSERT INTO challenges (tenant_id, case_id, hypothesis_id, objections,"
            " evidence_ids, agent_role) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (*self._case, hypothesis_id, self._store.mask(objections), evidence_ids, role),
        ).fetchone()["id"]

    def answer_challenge(self, challenge_id: str, answer: str, evidence_ids: list[str]) -> None:
        self._conn.execute(
            "UPDATE challenges SET answer = %s, answer_evidence_ids = %s,"
            " answered_at = clock_timestamp()"
            " WHERE tenant_id = %s AND case_id = %s AND id = %s AND answer IS NULL",
            (self._store.mask(answer), evidence_ids, *self._case, challenge_id),
        )

    def roles(self, refused_with: tuple[str, ...]) -> list[str]:
        """The roles that agents reported on calls that went through."""
        rows = self._conn.execute(
            "SELECT DISTINCT agent_role FROM events WHERE tenant_id = %s AND case_id = %s"
            " AND agent_role IS NOT NULL AND NOT coalesce(output_ref = ANY(%s), false)"
            " ORDER BY agent_role",
            (*self._case, list(refused_with)),
        ).fetchall()
        return [row["agent_role"] for row in rows]

    def evidence_links(self) -> list[dict[str, Any]]:
        return self._conn.execute(
            "SELECT id AS evidence_id, type, environment, app_version, summary FROM evidence"
            " WHERE tenant_id = %s AND case_id = %s ORDER BY captured_at, id",
            self._case,
        ).fetchall()

    def agent(self) -> dict[str, str | None]:
        return self._conn.execute(
            "SELECT skill_version, agent_host, model FROM cases WHERE tenant_id = %s AND id = %s",
            self._case,
        ).fetchone()

    def finish(self, outcome: str, environment: str | None, report: dict[str, Any]) -> str:
        """Save the report and hand the case to a reviewer."""
        report_id = self._conn.execute(
            "INSERT INTO reports (tenant_id, case_id, content) VALUES (%s, %s, %s) RETURNING id",
            (*self._case, Jsonb(self._store.mask(report))),
        ).fetchone()["id"]
        self._conn.execute(
            "UPDATE cases SET outcome = %s, outcome_environment = %s"
            " WHERE tenant_id = %s AND id = %s",
            (outcome, environment, *self._case),
        )
        self.move("awaiting_review")
        return report_id

    def owns(self, kind: str, record_id: str) -> bool:
        query = sql.SQL("SELECT 1 FROM {} WHERE tenant_id = %s AND case_id = %s AND id = %s")
        query = query.format(sql.Identifier(_OWNED[kind]))
        return self._conn.execute(query, (*self._case, record_id)).fetchone() is not None

    def count(self) -> None:
        self._conn.execute(
            "UPDATE cases SET budget = jsonb_set(budget, '{used,tool_calls}',"
            " to_jsonb((budget #>> '{used,tool_calls}')::int + 1))"
            " WHERE tenant_id = %s AND id = %s",
            self._case,
        )

    def count_step(self) -> None:
        self._conn.execute(
            "UPDATE cases SET budget = jsonb_set(budget, '{used,browser_steps}',"
            " to_jsonb((budget #>> '{used,browser_steps}')::int + 1))"
            " WHERE tenant_id = %s AND id = %s",
            self._case,
        )
        self.steps_left -= 1

    def save_test(self, journey: str, params: dict, assertion: dict) -> str:
        """The case's saved test for these, made if there is none."""
        mask = self._store.mask
        values = (journey, Jsonb(mask(params)), Jsonb(mask(assertion)))
        found = self._conn.execute(
            "SELECT id FROM saved_tests WHERE tenant_id = %s AND case_id = %s"
            " AND journey = %s AND params = %s AND assertion = %s",
            (*self._case, *values),
        ).fetchone()
        found = (
            found
            or self._conn.execute(
                "INSERT INTO saved_tests (tenant_id, case_id, journey, params, assertion)"
                " VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (*self._case, *values),
            ).fetchone()
        )
        return found["id"]

    def add_run(self, **fields: Any) -> str:
        """A test run's evidence. Its run ID is its own ID."""
        run_id = f"ev_{uuid.uuid4().hex}"
        return self._store.insert_evidence(
            self._conn, self._case[1], "test_run", id=run_id, run_id=run_id, **fields
        )

    def add_requests(self, requests: list[dict[str, Any]]) -> None:
        self._store.insert_requests(self._conn, self._case[1], requests)

    def fill_trace(self, request_id: str, trace_id: str) -> None:
        self._conn.execute(
            "UPDATE request_traces SET trace_id = %s"
            " WHERE tenant_id = %s AND case_id = %s AND request_id = %s AND trace_id IS NULL",
            (trace_id, *self._case, request_id),
        )

    def add_evidence(self, type: str, **fields: Any) -> str:
        return self._store.insert_evidence(self._conn, self._case[1], type, **fields)

    def facts(self) -> list[dict[str, Any]]:
        """What of each piece of evidence the findings are worked out from."""
        return self._conn.execute(_FACTS, self._case).fetchall()

    def hypotheses(self) -> list[dict[str, Any]]:
        return self._conn.execute(
            "SELECT id, status, statement, suspect, evidence_ids, alternatives, withdrawn_reason,"
            " verification"
            " FROM hypotheses WHERE tenant_id = %s AND case_id = %s ORDER BY claim_changed_at, id",
            self._case,
        ).fetchall()

    def _values(self, fields: dict[str, Any]) -> dict[str, Any]:
        values = {name: self._store.mask(fields[name]) for name in _WRITTEN if name in fields}
        return {k: Jsonb(v) if k in _JSON and v is not None else v for k, v in values.items()}

    def add_hypothesis(self, fields: dict[str, Any]) -> str:
        values = self._values(fields)
        query = sql.SQL("INSERT INTO hypotheses (tenant_id, case_id, {}) VALUES (%s, %s, {})")
        query = query.format(
            sql.SQL(", ").join(map(sql.Identifier, values)),
            sql.SQL(", ").join([sql.Placeholder()] * len(values)),
        ) + sql.SQL(" RETURNING id")
        return self._conn.execute(query, (*self._case, *values.values())).fetchone()["id"]

    def change_hypothesis(self, hypothesis_id: str, fields: dict[str, Any]) -> None:
        values = self._values(fields)
        query = sql.SQL(
            "UPDATE hypotheses SET {} WHERE tenant_id = %s AND case_id = %s AND id = %s"
        )
        sets = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(name)) for name in values
        )
        self._conn.execute(query.format(sets), (*values.values(), *self._case, hypothesis_id))

    def set_findings(self, findings: dict[str, Any]) -> None:
        self._conn.execute(
            "UPDATE cases SET findings = %s WHERE tenant_id = %s AND id = %s",
            (Jsonb(findings), *self._case),
        )

    def move(self, status: str) -> None:
        self._conn.execute(
            "UPDATE cases SET workflow_status = %s WHERE tenant_id = %s AND id = %s",
            (status, *self._case),
        )
        self.status = status


class PostgresCaseStore:
    def __init__(self, url: str, tenant: str, mask: Callable[[Any], Any]) -> None:
        self.url, self.tenant, self.mask = url, tenant, mask

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        """One connection and one transaction, committed when the block ends."""
        try:
            conn = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5)
        except psycopg.Error as error:
            raise StoreFailure(
                f"can't reach Rootproof's database: {type(error).__name__}"
            ) from None
        with conn:
            yield conn

    def users(self) -> tuple[str, str]:
        with self._connect() as conn:
            row = conn.execute("SELECT session_user AS login, current_user AS acting").fetchone()
        return row["login"], row["acting"]

    def create_case(
        self,
        source: str,
        text: str,
        claimed_ids: list[str] | None = None,
        reporter: str | None = None,
    ) -> str:
        reporter = self.mask(reporter)
        with self._connect() as conn:
            case_id = conn.execute(
                "INSERT INTO cases (tenant_id, door, reporter_user_id)"
                " VALUES (%s, 'complaint', %s) RETURNING id",
                (self.tenant, reporter),
            ).fetchone()["id"]
            claimed = None if claimed_ids is None else Jsonb(self.mask(claimed_ids))
            conn.execute(
                "INSERT INTO signals (tenant_id, case_id, source, text, reporter, claimed_ids)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (self.tenant, case_id, source, self.mask(text), reporter, claimed),
            )
        return case_id

    def status(self, case_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT workflow_status FROM cases WHERE tenant_id = %s AND id = %s",
                (self.tenant, case_id),
            ).fetchone()
        return row and row["workflow_status"]

    def start_budget(self, case_id: str, limits: dict[str, float]) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE cases SET budget = jsonb_build_object('limits', %s::jsonb, 'used',"
                " jsonb_build_object('tool_calls', 0, 'browser_steps', 0, 'verify_attempts', 0),"
                " 'started_at', clock_timestamp(), 'waited_s', 0)"
                " WHERE tenant_id = %s AND id = %s AND budget IS NULL",
                (Jsonb(limits), self.tenant, case_id),
            )

    def record_agent(
        self,
        case_id: str,
        skill_version: str | None,
        agent_host: str | None,
        model: str | None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE cases SET skill_version = COALESCE(%s, skill_version),"
                " agent_host = COALESCE(%s, agent_host), model = COALESCE(%s, model)"
                " WHERE tenant_id = %s AND id = %s AND outcome IS NULL",
                (skill_version, self.mask(agent_host), self.mask(model), self.tenant, case_id),
            )

    @contextmanager
    def locked(self, case_id: str) -> Iterator[_Locked]:
        with self._connect() as conn:
            # NO KEY, so that events and evidence can still be added to the case meanwhile.
            row = conn.execute(
                f"SELECT workflow_status, budget, {_ELAPSED} FROM cases"  # noqa: S608
                " WHERE tenant_id = %s AND id = %s FOR NO KEY UPDATE",
                (self.tenant, case_id),
            ).fetchone()
            yield _Locked(self, conn, case_id, row)

    @contextmanager
    def _session(self) -> Iterator[psycopg.Connection]:
        """A connection with no transaction open, to hold a lock on."""
        try:
            conn = psycopg.connect(
                self.url, autocommit=True, row_factory=dict_row, connect_timeout=5
            )
        except psycopg.Error as error:
            raise StoreFailure(
                f"can't reach Rootproof's database: {type(error).__name__}"
            ) from None
        try:
            yield conn
        finally:
            conn.close()  # which lets the locks go

    @staticmethod
    def _take(conn: psycopg.Connection, first: int, second: int | str) -> bool:
        key = "%s" if isinstance(second, int) else "hashtext(%s)"
        query = f"SELECT pg_try_advisory_lock(%s, {key}) AS taken"  # noqa: S608
        return conn.execute(query, (first, second)).fetchone()["taken"]

    @contextmanager
    def verification(self, case_id: str) -> Iterator[Callable[[], bool] | None]:
        with self._session() as conn:
            if not (
                self._take(conn, *_ONE_VERIFICATION) and self._take(conn, _CASE_VERIFYING, case_id)
            ):
                yield None
                return

            def alive() -> bool:
                try:
                    conn.execute("SELECT 1")
                except psycopg.Error:
                    return False
                return True

            yield alive

    @contextmanager
    def abandoned(self, case_id: str) -> Iterator[bool]:
        with self._session() as conn:
            yield self._take(conn, _CASE_VERIFYING, case_id)

    def report(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT content FROM reports WHERE tenant_id = %s AND case_id = %s",
                (self.tenant, case_id),
            ).fetchone()
        return row and row["content"]

    def view(self, case_id: str) -> dict[str, Any]:
        case = (self.tenant, case_id)
        with self._connect() as conn:
            columns = "workflow_status, reporter_user_id, hypothesis, findings, budget"
            columns += ", outcome, outcome_environment"
            row = conn.execute(
                f"SELECT {columns}, {_ELAPSED} FROM cases"  # noqa: S608
                " WHERE tenant_id = %s AND id = %s",
                case,
            ).fetchone()

            def rows(columns: str, table: str, order: str) -> list[dict]:
                query = f"SELECT {columns} FROM {table}"  # noqa: S608
                query += f" WHERE tenant_id = %s AND case_id = %s ORDER BY {order}"
                return conn.execute(query, case).fetchall()

            signals = rows("source, text, claimed_ids, received_at", "signals", "received_at, id")
            causes = rows(
                "id AS hypothesis_id, statement, suspect, status, evidence_ids, alternatives,"
                " withdrawn_reason",
                "hypotheses",
                "claim_changed_at, id",
            )
            challenges = rows(
                "id AS challenge_id, hypothesis_id, objections, evidence_ids, agent_role,"
                " answer, answer_evidence_ids",
                "challenges",
                "created_at, id",
            )
        budget, left = row["budget"], None
        if budget:
            left = {
                name: max(limit - budget["used"].get(name, 0), 0)
                for name, limit in budget["limits"].items()
                if name != "minutes"
            }
            left["minutes"] = round(max(budget["limits"]["minutes"] - row["elapsed_s"] / 60, 0), 1)
        return {
            "case_id": case_id,
            "workflow_status": row["workflow_status"],
            "reporter_user_id": row["reporter_user_id"],
            "findings": row["findings"],
            "outcome": row["outcome"],
            "outcome_environment": row["outcome_environment"],
            "budget_left": left,
            "untrusted": {
                "signals": signals,
                "hypothesis": row["hypothesis"],
                "causes": causes,
                "challenges": challenges,
            },
        }

    def set_hypothesis(self, case_id: str, hypothesis: dict[str, Any]) -> bool:
        with self._connect() as conn:
            done = conn.execute(
                # 'reporting' too: the budget may have run out, and another call moved the case
                # on, after this one was let in. Its result still counts.
                "UPDATE cases SET hypothesis = %s, workflow_status = CASE workflow_status"
                " WHEN 'new' THEN 'investigating' ELSE workflow_status END"
                " WHERE tenant_id = %s AND id = %s"
                " AND workflow_status IN ('new', 'investigating', 'reporting')",
                (Jsonb(self.mask(hypothesis)), self.tenant, case_id),
            )
            return done.rowcount == 1

    def add_evidence(self, case_id: str, type: str, **fields: Any) -> str:
        with self._connect() as conn:
            return self.insert_evidence(conn, case_id, type, **fields)

    def insert_evidence(
        self,
        conn: psycopg.Connection,
        case_id: str,
        type: str,
        *,
        id: str | None = None,
        summary: str | None = None,
        content: Any = None,
        uri: str | None = None,
        app_version: str | None = None,
        environment: str | None = None,
        fixture: str | None = None,
        assertion: dict | None = None,
        run_id: str | None = None,
        request_id: str | None = None,
    ) -> str:
        """The one place evidence is saved, masked on its way in."""

        def stored(value: Any) -> Any:
            return None if value is None else Jsonb(self.mask(value))

        def kept(value: str | None) -> str | None:
            return None if value is None else clean(value)

        return conn.execute(
            "INSERT INTO evidence (id, tenant_id, case_id, type, summary, content, uri,"
            " app_version, environment, fixture, assertion, run_id, request_id)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                id or f"ev_{uuid.uuid4().hex}",
                self.tenant,
                case_id,
                type,
                self.mask(summary),
                stored(content),
                self.mask(uri),
                kept(app_version),
                environment,
                self.mask(fixture),
                stored(assertion),
                kept(run_id),
                kept(request_id),
            ),
        ).fetchone()["id"]

    def scenario(self, case_id: str) -> Scenario:
        """For a test run, and nothing else: it holds the answer."""
        with self._connect() as conn:
            found = (
                conn.execute(
                    "SELECT case_scenario(%s, %s) AS scenario", (self.tenant, case_id)
                ).fetchone()["scenario"]
                or {}
            )
        return Scenario(frozenset(found.get("flags", ())), frozenset(found.get("stopped", ())))

    def set_scenario(self, flags: list[str], stopped: list[str]) -> None:
        """What each case made from now on copies. It can't be read back."""
        scenario = Jsonb({"flags": flags, "stopped": stopped})
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO environment_scenarios (tenant_id, scenario) VALUES (%s, %s)"
                " ON CONFLICT (tenant_id) DO UPDATE SET scenario = %s",
                (self.tenant, scenario, scenario),
            )

    def reporter(self, case_id: str) -> str | None:
        with self._connect() as conn:
            return conn.execute(
                "SELECT reporter_user_id FROM cases WHERE tenant_id = %s AND id = %s",
                (self.tenant, case_id),
            ).fetchone()["reporter_user_id"]

    def requests(self, case_id: str) -> list[dict[str, Any]]:
        """The requests saved for this case, in the order they were saved."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT r.request_id, r.environment, r.trace_id, r.user_id, r.order_id,"
                " r.run_id, e.fixture FROM request_traces r LEFT JOIN evidence e"
                " ON e.tenant_id = r.tenant_id AND e.case_id = r.case_id AND e.id = r.run_id"
                " WHERE r.tenant_id = %s AND r.case_id = %s"
                " AND r.run_id IS DISTINCT FROM 'discarded' ORDER BY r.confirmed_at, r.id",
                (self.tenant, case_id),
            ).fetchall()

    def from_test_runs(self, request_ids: list[str]) -> set[str]:
        """Those of these requests that a test run of any case made."""
        with self._connect() as conn:
            found = conn.execute(
                "SELECT request_id FROM request_traces WHERE tenant_id = %s"
                " AND request_id = ANY(%s) AND run_id IS NOT NULL",
                (self.tenant, request_ids),
            ).fetchall()
        return {row["request_id"] for row in found}

    def add_requests(self, case_id: str, requests: list[dict[str, Any]]) -> None:
        with self._connect() as conn:
            self.insert_requests(conn, case_id, requests)

    def insert_requests(
        self, conn: psycopg.Connection, case_id: str, requests: list[dict[str, Any]]
    ) -> None:
        columns = ("request_id", "trace_id", "user_id", "order_id", "environment", "run_id")
        for request in requests:
            conn.execute(
                "INSERT INTO request_traces (tenant_id, case_id, request_id, trace_id, user_id,"
                " order_id, environment, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"
                " ON CONFLICT (tenant_id, case_id, request_id) DO NOTHING",
                (self.tenant, case_id, *(request.get(name) for name in columns)),
            )

    def add_waited(self, case_id: str, seconds: float) -> None:
        """Time spent waiting for another run's turn does not count against the budget."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE cases SET budget = jsonb_set(budget, '{waited_s}',"
                " to_jsonb((budget ->> 'waited_s')::float + %s))"
                " WHERE tenant_id = %s AND id = %s",
                (seconds, self.tenant, case_id),
            )

    def evidence_list(self, case_id: str, type: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            return conn.execute(
                "SELECT id AS evidence_id, type, summary, environment, app_version, captured_at"
                " FROM evidence WHERE tenant_id = %s AND case_id = %s"
                " AND (%s::text IS NULL OR type = %s) ORDER BY captured_at, id",
                (self.tenant, case_id, type, type),
            ).fetchall()

    def evidence(self, case_id: str, evidence_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            return conn.execute(
                "SELECT id AS evidence_id, type, summary, content, uri, environment, app_version,"
                " fixture, assertion, run_id, request_id, captured_at"
                " FROM evidence WHERE tenant_id = %s AND case_id = %s AND id = %s",
                (self.tenant, case_id, evidence_id),
            ).fetchone()

    def record_event(
        self,
        case_id: str,
        role: str | None,
        tool: str,
        input_ref: str,
        output_ref: str | None,
        duration_ms: int,
        kind: str = "tool_call",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (tenant_id, case_id, kind, agent_role, tool, input_ref,"
                " output_ref, started_at, duration_ms) VALUES (%s, %s, %s, %s, %s, %s, %s,"
                " clock_timestamp() - make_interval(secs => %s), %s)",
                (
                    self.tenant,
                    case_id,
                    kind,
                    role,
                    self.mask(tool),
                    self.mask(input_ref),
                    output_ref,
                    duration_ms / 1000,
                    duration_ms,
                ),
            )

    def stop(self, case_id: str | None = None) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "UPDATE cases SET workflow_status = 'stopped' WHERE tenant_id = %s"
                " AND (%s::text IS NULL OR id = %s)"
                " AND workflow_status NOT IN ('closed', 'stopped') RETURNING id",
                (self.tenant, case_id, case_id),
            ).fetchall()
        return [row["id"] for row in rows]
