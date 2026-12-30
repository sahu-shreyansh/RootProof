"""Cases in Rootproof's PostgreSQL database.

Every query names the tenant, and every free text is masked here, on its way in. Nothing else
inserts evidence, so no tool can store it unmasked.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from rootproof.connectors.case_store import StoreFailure
from rootproof.core.masking import clean

_OWNED = {"evidence": "evidence", "hypothesis": "hypotheses", "challenge": "challenges"}
_ELAPSED = (
    "extract(epoch FROM clock_timestamp() - (budget ->> 'started_at')::timestamptz)::float"
    " - (budget ->> 'waited_s')::float AS elapsed_s"
)


def _spent(budget: dict, elapsed_s: float) -> bool:
    limits = budget["limits"]
    return (
        budget["used"]["tool_calls"] >= limits["tool_calls"] or elapsed_s >= limits["minutes"] * 60
    )


class _Locked:
    def __init__(self, conn: psycopg.Connection, tenant: str, case_id: str, row: dict) -> None:
        self._conn, self._case = conn, (tenant, case_id)
        self.status = row["workflow_status"]
        self.spent = _spent(row["budget"], row["elapsed_s"])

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

    @contextmanager
    def locked(self, case_id: str) -> Iterator[_Locked]:
        with self._connect() as conn:
            # NO KEY, so that events and evidence can still be added to the case meanwhile.
            row = conn.execute(
                f"SELECT workflow_status, budget, {_ELAPSED} FROM cases"  # noqa: S608
                " WHERE tenant_id = %s AND id = %s FOR NO KEY UPDATE",
                (self.tenant, case_id),
            ).fetchone()
            yield _Locked(conn, self.tenant, case_id, row)

    def view(self, case_id: str) -> dict[str, Any]:
        case = (self.tenant, case_id)
        with self._connect() as conn:
            columns = "workflow_status, reporter_user_id, hypothesis, findings, outcome, budget"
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

    def add_evidence(
        self,
        case_id: str,
        type: str,
        *,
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
        def stored(value: Any) -> Any:
            return None if value is None else Jsonb(self.mask(value))

        def kept(value: str | None) -> str | None:
            return None if value is None else clean(value)

        with self._connect() as conn:
            return conn.execute(
                "INSERT INTO evidence (tenant_id, case_id, type, summary, content, uri,"
                " app_version, environment, fixture, assertion, run_id, request_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (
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
