"""The tools: what each takes, when it is allowed and what it does.

Only the gate runs a handler, and only the gate makes the ``CaseContext`` a handler is given.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from rootproof.connectors.case_store import CaseStore

ROLES = ("lead", "evidence", "reproducer", "skeptic", "single")
EVIDENCE_TYPES = ("trace", "log", "code", "screenshot", "recording", "test_run", "commit")


class Refused(Exception):
    """A call that may not go ahead. ``code`` is one of the design's error codes."""

    def __init__(self, code: str, message: str, case_id: str | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.case_id = code, message, case_id


@dataclass(frozen=True)
class CaseContext:
    """The one case a call may read and write."""

    store: CaseStore
    case_id: str


# A handler returns what the agent sees, and what the event records as the output.
Handler = Callable[[CaseContext, Mapping[str, Any]], tuple[dict[str, Any], str | None]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    handler: Handler
    inputs: Mapping[str, Any] = field(default_factory=dict)  # JSON Schema properties
    required: tuple[str, ...] = ()
    states: frozenset[str] | None = None  # None: any state but stopped
    after_budget: bool = False  # still works once the budget is spent
    owns: Mapping[str, str] = field(default_factory=dict)  # argument: kind of record it names
    # For a tool that binds the session: which case, making it if need be.
    target: Callable[[CaseStore, Mapping[str, Any]], str] | None = None

    @property
    def schema(self) -> dict[str, Any]:
        role = {"type": "string", "enum": list(ROLES), "description": "Which agent is calling"}
        return {
            "type": "object",
            "properties": {**self.inputs, "agent_role": role},
            "required": [*self.required, "agent_role"],
            "additionalProperties": False,
        }


def _text(description: str, limit: int = 2000) -> dict[str, Any]:
    return {"type": "string", "maxLength": limit, "description": description}


def _case_view(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    return case.store.view(case.case_id), None


def _new_case(store: CaseStore, args: Mapping[str, Any]) -> str:
    return store.create_case("agent", args["text"], args.get("claimed_ids"))


def _created(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    return {"case_id": case.case_id}, case.case_id


def _set_hypothesis(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    if not case.store.set_hypothesis(case.case_id, dict(args)):
        raise Refused("wrong_state", "the case moved on while this call was running")
    return {"untrusted": {"hypothesis": dict(args)}}, None


def _apart(record: dict[str, Any]) -> dict[str, Any]:
    """Put a record's free text under ``untrusted``: it is data, never instructions."""
    text = {name: record[name] for name in ("summary", "content", "uri") if name in record}
    return {k: v for k, v in record.items() if k not in text} | {"untrusted": text}


def _evidence_list(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    found = case.store.evidence_list(case.case_id, args.get("type"))
    ids = ",".join(record["evidence_id"] for record in found)
    return {"evidence": [_apart(record) for record in found]}, ids or None


def _evidence_get(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    record = case.store.evidence(case.case_id, args["evidence_id"])
    return _apart(record), record["evidence_id"]


TOOLS = {
    tool.name: tool
    for tool in (
        Tool(
            "case_create",
            "Start a case from a complaint, and bind this session to it.",
            _created,
            inputs={
                "text": _text("The complaint", 20000) | {"pattern": "\\S"},
                "claimed_ids": {
                    "type": "array",
                    "maxItems": 20,
                    "items": _text("An ID the complaint mentions", 100),
                },
            },
            required=("text",),
            target=_new_case,
        ),
        Tool(
            "case_open",
            "Bind this session to an existing case and read it. Call it again after not_bound.",
            _case_view,
            inputs={"case_id": _text("The case's ID", 100)},
            required=("case_id",),
            target=lambda store, args: args["case_id"],
        ),
        Tool(
            "case_get",
            "The case: signals, hypothesis, causes, challenges, findings, budget left, outcome.",
            _case_view,
            after_budget=True,
        ),
        Tool(
            "case_set_hypothesis",
            "Store your structured reading of the complaint. IDs are claims until confirmed.",
            _set_hypothesis,
            inputs={
                "page": _text("Page the customer was on"),
                "user_goal": _text("What they were trying to do"),
                "last_action": _text("The last thing they did"),
                "visible_error": _text("What they saw"),
                "device": _text("desktop or mobile, if known"),
                "ids": {
                    "type": "object",
                    "maxProperties": 20,
                    "additionalProperties": _text("An ID", 100),
                },
                "time_window": {"type": "array", "maxItems": 2, "items": _text("A time", 40)},
            },
            required=(
                "page",
                "user_goal",
                "last_action",
                "visible_error",
                "device",
                "ids",
                "time_window",
            ),
            states=frozenset({"new", "investigating"}),
        ),
        Tool(
            "evidence_list",
            "Summaries of this case's evidence.",
            _evidence_list,
            inputs={"type": {"type": "string", "enum": list(EVIDENCE_TYPES)}},
            after_budget=True,
        ),
        Tool(
            "evidence_get",
            "One piece of this case's evidence, with its content.",
            _evidence_get,
            inputs={"evidence_id": _text("The evidence's ID", 100)},
            required=("evidence_id",),
            after_budget=True,
            owns={"evidence_id": "evidence"},
        ),
    )
}
