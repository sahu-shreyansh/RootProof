"""The tools: what each takes, when it is allowed and what it does.

Only the gate runs a handler, and only the gate makes the ``CaseContext`` a handler is given.
"""

from collections.abc import Mapping
from typing import Any

from rootproof.connectors.case_store import CaseStore
from rootproof.core.cases import finish, hypotheses, locate, observe, runs, verify
from rootproof.core.cases.base import AGENT, ROLES, CaseContext, Refused, Tool, filled, text

__all__ = ["ROLES", "TOOLS", "CaseContext", "Refused", "Tool"]

EVIDENCE_TYPES = ("trace", "log", "code", "screenshot", "recording", "test_run", "commit")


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
                "text": filled("The complaint", 20000),
                "claimed_ids": {
                    "type": "array",
                    "maxItems": 20,
                    "items": text("An ID the complaint mentions", 100),
                },
                **AGENT,
            },
            required=("text",),
            target=_new_case,
        ),
        Tool(
            "case_open",
            "Bind this session to an existing case and read it. Call it again after not_bound.",
            _case_view,
            inputs={"case_id": text("The case's ID", 100), **AGENT},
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
                "page": text("Page the customer was on"),
                "user_goal": text("What they were trying to do"),
                "last_action": text("The last thing they did"),
                "visible_error": text("What they saw"),
                "device": text("desktop or mobile, if known"),
                "ids": {
                    "type": "object",
                    "maxProperties": 20,
                    "additionalProperties": text("An ID", 100),
                },
                "time_window": {"type": "array", "maxItems": 2, "items": text("A time", 40)},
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
        *hypotheses.TOOLS,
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
            inputs={"evidence_id": text("The evidence's ID", 100)},
            required=("evidence_id",),
            after_budget=True,
            owns={"evidence_id": "evidence"},
        ),
        *runs.TOOLS,
        *observe.TOOLS,
        *locate.TOOLS,
        *verify.TOOLS,
        *finish.TOOLS,
    )
}
