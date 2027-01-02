"""The one way to a tool. It checks every call, in the design's order, and records it.

A gate is one session. It binds to one case and never to a second.
"""

import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import asdict, replace
from typing import Any

from jsonschema import Draft202012Validator

from rootproof.connectors.case_store import CaseStore, LockedCase
from rootproof.connectors.code import Code
from rootproof.core.cases import verify
from rootproof.core.cases.base import AGENT
from rootproof.core.cases.limits import Limits
from rootproof.core.cases.observe import Observability
from rootproof.core.cases.tools import ROLES, TOOLS, CaseContext, Refused, Tool
from rootproof.core.masking import clean
from rootproof.core.reproduce.testbed import Testbed

NOT_BOUND = "this session is not bound to a case: call case_open with the case ID again"
# States a case leaves for reporting once its budget is spent.
_INVESTIGATING = ("new", "investigating", "awaiting_answer")

# Sizes, in characters. The longest arguments any tool accepts are well under the first.
MAX_ARGUMENTS = 100_000
MAX_EVENT_INPUT = 25_000
MAX_NAME = 100
_CUT = " ... [cut]"

log = logging.getLogger("rootproof.gate")


class Gate:
    def __init__(
        self,
        store: CaseStore,
        mask: Callable[[Any], Any],
        limits: Limits,
        tools: Mapping[str, Tool] = TOOLS,
        testbed: Testbed | None = None,
        observe: Observability | None = None,
        code: Code | None = None,
    ) -> None:
        self.store, self.mask, self.limits, self.tools = store, mask, limits, tools
        self.testbed, self.observe, self.code = testbed, observe, code
        self.case_id: str | None = None
        self.agent_host: str | None = None  # the program the agents run in, from its handshake
        self._binding = threading.Lock()

    def call(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        report: Callable[[str], None] = lambda step: None,
    ) -> tuple[bool, dict]:
        """Whether the call went ahead, and what to send back. Both are masked."""
        started = time.monotonic()
        name = clean(name)[:MAX_NAME]
        arguments = {_tidy(key): _tidy(value) for key, value in (arguments or {}).items()}
        role = arguments.pop("agent_role", None)
        given = {} if role is None else {"agent_role": role}
        # Measured before anything is masked, which takes longer the more there is.
        size = len(json.dumps(arguments, default=str))
        record_on = self.case_id
        try:
            tool = self.tools.get(name)
            if tool is None:
                raise Refused("invalid", "there is no such tool")
            if size > MAX_ARGUMENTS:
                raise Refused("invalid", f"the arguments are over {MAX_ARGUMENTS} characters")
            if tool.target:
                result, output = self._bind(tool, arguments, given)
            else:
                result, output = self._run(tool, arguments, given, report)
            ok, record_on = True, self.case_id
        except Refused as refused:
            ok, output = False, refused.code
            result = {"code": refused.code, "message": refused.message}
            record_on = record_on or refused.case_id
        except Exception as error:
            ok, output, result = False, "internal", self._internal(name, error)
            record_on = self.case_id
        try:
            if record_on:
                self.store.record_event(
                    record_on,
                    role if role in ROLES else None,
                    name,
                    self._input(arguments, size),
                    output,
                    round((time.monotonic() - started) * 1000),
                )
            return ok, self.mask(json.loads(json.dumps(result, default=_as_text)))
        except Exception as error:
            return False, self._internal(name, error)

    def _input(self, arguments: dict, size: int) -> str:
        """What an event keeps of a call's arguments: masked, and only the start of a long one."""
        if size > MAX_ARGUMENTS:
            return f"[not kept: {size} characters]"
        text = json.dumps(self.mask(arguments), default=str)
        if len(text) <= MAX_EVENT_INPUT:
            return text
        return text[: MAX_EVENT_INPUT - len(_CUT)] + _CUT

    def _internal(self, name: str, error: Exception) -> dict:
        # Only the type: the text may quote a value, which can be a name or an address.
        log.error("%s failed: %s", self.mask(name), type(error).__name__)
        return {"code": "internal", "message": type(error).__name__}

    def _run(
        self, tool: Tool, arguments: dict, given: dict, report: Callable[[str], None]
    ) -> tuple[dict, str | None]:
        case_id = self.case_id
        if case_id is None:
            raise Refused("not_bound", NOT_BOUND)
        context = CaseContext(
            self.store,
            case_id,
            self.testbed,
            report,
            self.mask,
            self.observe,
            self.code,
            role=given.get("agent_role"),
        )
        with tool.hold(context) if tool.hold else nullcontext() as held:
            # The case is locked from the first check to the count, so that two calls can't
            # both take the last of the budget. It is let go before the tool runs.
            with self.store.locked(case_id) as case:
                refused = self._check(tool, case, arguments, given)
                if refused is None and tool.hold and held is None:
                    refused = Refused("invalid", tool.busy)
                if refused is None and not case.spent:
                    case.count()
                    if tool.browser_step:
                        case.count_step()
            if refused:
                raise refused  # outside the block, so a move to reporting is kept
            return tool.handler(replace(context, held=held), self.mask(arguments))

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
        if tool.browser_step and case.steps_left <= 0:
            return Refused("budget_exhausted", "the case has no browser steps left")
        for argument, kind in tool.owns.items():
            wanted = arguments.get(argument)
            # Longer lists than any tool takes are turned away by the shape check.
            for one in wanted[:100] if isinstance(wanted, list) else [wanted]:
                if isinstance(one, str) and not case.owns(kind, one):
                    return Refused("not_found", f"no such {kind} on this case")
        if refused := _wrong_shape(tool, arguments | given):
            return refused
        if tool.validate and (why := tool.validate(self.testbed, self.mask(arguments))):
            return Refused("invalid", why)
        if tool.precheck and (refused := tool.precheck(case, self.mask(arguments))):
            return refused
        return None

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
            told = self.mask({name: arguments.get(name) for name in AGENT})
            self.store.record_agent(case_id, agent_host=self.agent_host, **told)
            self.case_id = case_id
        if status == "verifying":
            verify.recover(self.store, case_id)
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


def _tidy(value: Any) -> Any:
    """``value`` without the characters that can't be stored, however deeply it is nested."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {_tidy(key): _tidy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_tidy(item) for item in value]
    return value


def _as_text(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)
