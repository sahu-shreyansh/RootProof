"""The one way to a tool. It checks every call, in the design's order, and records it.

A gate is one session. It binds to one case and never to a second.
"""

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

from jsonschema import Draft202012Validator

from rootproof.connectors.case_store import CaseStore, LockedCase
from rootproof.core.cases.limits import Limits
from rootproof.core.cases.tools import ROLES, TOOLS, CaseContext, Refused, Tool

NOT_BOUND = "this session is not bound to a case: call case_open with the case ID again"
# States a case leaves for reporting once its budget is spent.
_INVESTIGATING = ("new", "investigating", "awaiting_answer")

log = logging.getLogger("rootproof.gate")


class Gate:
    def __init__(
        self,
        store: CaseStore,
        mask: Callable[[Any], Any],
        limits: Limits,
        tools: Mapping[str, Tool] = TOOLS,
    ) -> None:
        self.store, self.mask, self.limits, self.tools = store, mask, limits, tools
        self.case_id: str | None = None
        self._binding = threading.Lock()

    def call(self, name: str, arguments: Mapping[str, Any] | None = None) -> tuple[bool, dict]:
        """Whether the call went ahead, and what to send back. Both are masked."""
        started = time.monotonic()
        arguments = dict(arguments or {})
        role = arguments.pop("agent_role", None)
        given = {} if role is None else {"agent_role": role}
        record_on = self.case_id
        try:
            tool = self.tools.get(name)
            if tool is None:
                raise Refused("invalid", "there is no such tool")
            run = self._bind if tool.target else self._run
            result, output = run(tool, arguments, given)
            ok, record_on = True, self.case_id
        except Refused as refused:
            ok, output = False, refused.code
            result = {"code": refused.code, "message": refused.message}
            record_on = record_on or refused.case_id
        except Exception as error:
            # Only the type: the text may quote a value, which can be a name or an address.
            log.error("%s failed: %s", self.mask(name), type(error).__name__)
            ok, output = False, "internal"
            result = {"code": "internal", "message": type(error).__name__}
            record_on = self.case_id
        if record_on:
            self.store.record_event(
                record_on,
                role if role in ROLES else None,
                name,
                json.dumps(self.mask(arguments), default=str),
                output,
                round((time.monotonic() - started) * 1000),
            )
        return ok, self.mask(json.loads(json.dumps(result, default=_as_text)))

    def _run(self, tool: Tool, arguments: dict, given: dict) -> tuple[dict, str | None]:
        case_id = self.case_id
        if case_id is None:
            raise Refused("not_bound", NOT_BOUND)
        # The case is locked from the first check to the count, so that two calls can't both
        # take the last of the budget. It is let go before the tool runs.
        with self.store.locked(case_id) as case:
            refused = self._check(tool, case, arguments, given)
            if refused is None and not case.spent:
                case.count()
        if refused:
            raise refused  # outside the block, so a move to reporting is kept
        return tool.handler(CaseContext(self.store, case_id), self.mask(arguments))

    def _check(self, tool: Tool, case: LockedCase, arguments: dict, given: dict) -> Refused | None:
        if case.status == "stopped":
            return Refused("stopped", "the case is stopped")
        allowed = tool.states is None or case.status in tool.states
        if not allowed and not (case.spent and case.status == "reporting"):
            return Refused("wrong_state", f"{tool.name} is not allowed while {case.status}")
        if case.spent:
            if case.status in _INVESTIGATING:
                case.move("reporting")
            if not tool.after_budget:
                return Refused("budget_exhausted", "the case's budget is spent")
        for argument, kind in tool.owns.items():
            wanted = arguments.get(argument)
            if isinstance(wanted, str) and not case.owns(kind, wanted):
                return Refused("not_found", f"no such {kind} on this case")
        return _wrong_shape(tool, arguments | given)

    def _bind(self, tool: Tool, arguments: dict, given: dict) -> tuple[dict, str | None]:
        with self._binding:
            bound = self.case_id
            if refused := _wrong_shape(tool, arguments | given):
                raise refused
            new = tool.name == "case_create"
            if bound and (new or arguments["case_id"] != bound):
                raise Refused("out_of_scope", "this session is bound to another case")
            case_id = tool.target(self.store, self.mask(arguments))
            status = self.store.status(case_id)
            if status is None:
                raise Refused("not_found", "no such case")
            if status == "stopped":
                raise Refused("stopped", "the case is stopped", case_id=case_id)
            self.store.start_budget(case_id, asdict(self.limits))
            self.case_id = case_id
        return tool.handler(CaseContext(self.store, case_id), self.mask(arguments))


def _wrong_shape(tool: Tool, arguments: dict) -> Refused | None:
    errors = sorted(Draft202012Validator(tool.schema).iter_errors(arguments), key=str)
    if not errors:
        return None
    first = errors[0]
    # The validator's own messages quote what was sent, so only the missing-name one is used.
    if first.validator == "required":
        return Refused("invalid", first.message)
    where = ".".join(str(part) for part in first.path if part in tool.schema["properties"])
    return Refused("invalid", f"{where or 'arguments'}: {first.validator} is not met")


def _as_text(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)
