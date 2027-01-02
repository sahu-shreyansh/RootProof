"""The tools for possible causes."""

from collections.abc import Mapping
from typing import Any

from rootproof.core.cases.base import CaseContext, Refused, Tool, check_open, filled, text
from rootproof.core.cases.findings import refresh

FIELDS = ("statement", "suspect", "evidence_ids", "alternatives")
_NAME = filled("Never a line number", 300)


def _object(**properties: Any) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_INPUTS = {
    "statement": filled("The possible cause"),
    "suspect": {
        "anyOf": [_object(file=_NAME, function=_NAME), _object(service=_NAME)],
        "description": "{file, function}, or {service} by the name its telemetry gives it",
    },
    "evidence_ids": {"type": "array", "maxItems": 50, "items": text("Evidence on this case", 100)},
    "alternatives": {
        "type": "array",
        "maxItems": 10,
        "items": _object(statement=filled("Another cause"), note=filled("Why it is less likely")),
    },
}


def _shown(hypothesis: Mapping[str, Any]) -> dict[str, Any]:
    words = ("statement", "suspect", "alternatives", "withdrawn_reason")
    return {
        "hypothesis_id": hypothesis["id"],
        "status": hypothesis["status"],
        "evidence_ids": hypothesis["evidence_ids"],
        "untrusted": {name: hypothesis[name] for name in words},
    }


def _one(hypotheses: list[dict], hypothesis_id: str) -> dict:
    return next(h for h in hypotheses if h["id"] == hypothesis_id)


def _still_open(hypothesis: Mapping[str, Any]) -> None:
    if hypothesis["status"] not in ("open", "supported"):
        raise Refused("invalid", f"a {hypothesis['status']} hypothesis can't be changed")


def _record(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    with case.store.locked(case.case_id) as locked:
        check_open(locked.status)
        hypothesis_id = locked.add_hypothesis({k: args[k] for k in FIELDS if k in args})
        refresh(locked)
        made = _one(locked.hypotheses(), hypothesis_id)
    return _shown(made), hypothesis_id


def _change(case: CaseContext, hypothesis_id: str, changes: dict) -> tuple[dict, str]:
    with case.store.locked(case.case_id) as locked:
        check_open(locked.status)
        _still_open(_one(locked.hypotheses(), hypothesis_id))
        if changes:
            locked.change_hypothesis(hypothesis_id, changes)
        refresh(locked)
        changed = _one(locked.hypotheses(), hypothesis_id)
    return _shown(changed), hypothesis_id


def _update(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    return _change(case, args["hypothesis_id"], {k: args[k] for k in FIELDS if k in args})


def _withdraw(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    changes = {"status": "withdrawn", "withdrawn_reason": args["reason"]}
    return _change(case, args["hypothesis_id"], changes)


_ID = {"hypothesis_id": text("The hypothesis", 100)}

TOOLS = (
    Tool(
        "hypothesis_record",
        "Record a possible cause. It is supported once it has an alternative and a failed run.",
        _record,
        inputs=_INPUTS,
        required=("statement",),
        states=frozenset({"investigating"}),
        owns={"evidence_ids": "evidence"},
    ),
    Tool(
        "hypothesis_update",
        "Change an open or supported cause. The server sets its status, not you.",
        _update,
        inputs=_ID | _INPUTS,
        required=("hypothesis_id",),
        states=frozenset({"investigating"}),
        owns={"hypothesis_id": "hypothesis", "evidence_ids": "evidence"},
    ),
    Tool(
        "hypothesis_withdraw",
        "Give up a cause that the evidence speaks against. This is final.",
        _withdraw,
        inputs=_ID | {"reason": filled("What speaks against it")},
        required=("hypothesis_id", "reason"),
        states=frozenset({"investigating", "reporting"}),
        after_budget=True,
        owns={"hypothesis_id": "hypothesis"},
    ),
)
