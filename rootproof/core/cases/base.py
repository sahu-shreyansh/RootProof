"""What a tool is made of. Only the gate runs a handler, and only it makes a ``CaseContext``."""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rootproof.connectors.case_store import CaseStore, LockedCase
from rootproof.connectors.code import Code
from rootproof.core.reproduce.testbed import Testbed

if TYPE_CHECKING:
    from rootproof.core.cases.observe import Observability

ROLES = ("lead", "evidence", "reproducer", "skeptic", "single")
# Every code a refused or failed call ends with. An event keeps it as the call's output.
ERROR_CODES = (
    "not_bound",
    "stopped",
    "wrong_state",
    "budget_exhausted",
    "challenge_required",
    "invalid",
    "not_found",
    "out_of_scope",
    "unavailable",
    "internal",
)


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
    testbed: Testbed | None = None
    report: Callable[[str], None] = lambda step: None  # says how far a long call has got
    mask: Callable[[Any], Any] = lambda value: value
    observe: "Observability | None" = None
    code: Code | None = None
    held: Any = None  # what the tool's ``hold`` gave
    role: str | None = None  # as the agent reported it: recorded, never checked for access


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
    browser_step: bool = False  # also takes one of the case's browser steps
    owns: Mapping[str, str] = field(default_factory=dict)  # argument: kind of record it names
    # For a tool that binds the session: which case, making it if need be.
    target: Callable[[CaseStore, Mapping[str, Any]], str] | None = None
    # What the schema can't say. Returns why not, before anything is counted.
    validate: Callable[[Testbed | None, Mapping[str, Any]], str | None] | None = None
    # What only the case can say. Why the call may not go ahead, before anything is counted.
    precheck: Callable[[LockedCase, Mapping[str, Any]], "Refused | None"] | None = None
    # Something only one call may have at a time, held until the handler ends. A call that
    # gets None is refused with ``busy``, and nothing is counted.
    hold: Callable[[CaseContext], AbstractContextManager[Any]] | None = None
    busy: str = ""

    @property
    def schema(self) -> dict[str, Any]:
        role = {"type": "string", "enum": list(ROLES), "description": "Which agent is calling"}
        return {
            "type": "object",
            "properties": {**self.inputs, "agent_role": role},
            "required": [*self.required, "agent_role"],
            "additionalProperties": False,
        }


def text(description: str, limit: int = 2000) -> dict[str, Any]:
    return {"type": "string", "maxLength": limit, "description": description}


def filled(description: str, limit: int = 2000) -> dict[str, Any]:
    """Text that says something."""
    return text(description, limit) | {"pattern": "\\S"}


# What the agents run on. Only recorded, so that results can be told apart.
AGENT = {
    "skill_version": {
        "type": "string",
        "maxLength": 20,
        "pattern": r"^\d+\.\d+\.\d+$",
        "description": "The version of the skill you follow, if any",
    },
    "model": text("The ID of the model you are", 100),
}


def check_open(status: str) -> None:
    """The case may have been stopped or finished since the gate let the call in."""
    if status == "stopped":
        raise Refused("stopped", "the case was stopped: nothing more is recorded")
    if status in ("awaiting_review", "closed"):
        raise Refused("wrong_state", "the case is finished: nothing more is recorded")
