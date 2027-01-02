"""What Rootproof needs from the place it keeps cases. Adapters implement it.

A store belongs to one tenant, and masks personal data in everything it writes.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Protocol

from rootproof.connectors.test_environment import Scenario


class StoreFailure(RuntimeError):
    """The store can't be reached. Its message is shown, so it holds no address or password."""


class LockedCase(Protocol):
    """A case that no other call can check or count against until this one lets go."""

    status: str
    spent: bool  # no tool calls or no minutes left
    steps_left: int  # of the browser step budget

    attempts_left: int  # of the verification attempts

    def count_attempt(self) -> None: ...

    def saved_test(self, test_id: str) -> dict[str, Any]:
        """Its id, journey, params and assertion."""

    def challenges(self) -> list[dict[str, Any]]:
        """Oldest first. ``counts`` says one was made since its cause's claim last changed."""

    def add_challenge(
        self, hypothesis_id: str, objections: str, evidence_ids: list[str], role: str
    ) -> str: ...

    def answer_challenge(self, challenge_id: str, answer: str, evidence_ids: list[str]) -> None:
        """Only one with no answer yet."""

    def roles(self, refused_with: tuple[str, ...]) -> list[str]:
        """The roles on calls that did not end with one of these."""

    def agent(self) -> dict[str, str | None]:
        """What ``record_agent`` kept: ``skill_version``, ``agent_host`` and ``model``."""

    def evidence_links(self) -> list[dict[str, Any]]: ...

    def finish(self, outcome: str, environment: str | None, report: dict[str, Any]) -> str:
        """Save the report, set the outcome and move to ``awaiting_review``. The report's ID."""

    def owns(self, kind: str, record_id: str) -> bool:
        """Whether the ``evidence``, ``hypothesis``, ``challenge`` or ``test`` is this case's."""

    def count(self) -> None:
        """Take one tool call from the budget."""

    def count_step(self) -> None: ...

    def move(self, status: str) -> None: ...

    def save_test(self, journey: str, params: dict, assertion: dict) -> str: ...

    def add_run(self, **fields: Any) -> str:
        """Save a test run's evidence. Its run ID is its own ID."""

    def facts(self) -> list[dict[str, Any]]: ...

    def add_requests(self, requests: list[dict[str, Any]]) -> None: ...

    def fill_trace(self, request_id: str, trace_id: str) -> None: ...

    def add_evidence(self, type: str, **fields: Any) -> str: ...

    def hypotheses(self) -> list[dict[str, Any]]: ...

    def add_hypothesis(self, fields: dict[str, Any]) -> str: ...

    def change_hypothesis(self, hypothesis_id: str, fields: dict[str, Any]) -> None: ...

    def set_findings(self, findings: dict[str, Any]) -> None: ...


class CaseStore(Protocol):
    def users(self) -> tuple[str, str]:
        """The database user that logged in, and the one acting."""

    def create_case(
        self,
        source: str,
        text: str,
        claimed_ids: list[str] | None = None,
        reporter: str | None = None,
    ) -> str: ...

    def status(self, case_id: str) -> str | None:
        """None if there is no such case."""

    def start_budget(self, case_id: str, limits: dict[str, float]) -> None:
        """Start the clock, unless it has already started."""

    def record_agent(
        self,
        case_id: str,
        skill_version: str | None,
        agent_host: str | None,
        model: str | None,
    ) -> None:
        """What the agents run on. None leaves what was said before, and a finished case keeps
        what it has."""

    def locked(self, case_id: str) -> AbstractContextManager[LockedCase]: ...

    def verification(self, case_id: str) -> AbstractContextManager[Callable[[], bool] | None]:
        """Hold the one verification that may run. None if one is running already. The value
        says whether the hold is still there, and it goes if the server dies."""

    def abandoned(self, case_id: str) -> AbstractContextManager[bool]:
        """Whether nobody is verifying this case, holding it so that nobody starts to."""

    def report(self, case_id: str) -> dict[str, Any] | None:
        """The finished report, or None."""

    def view(self, case_id: str) -> dict[str, Any]: ...

    def set_hypothesis(self, case_id: str, hypothesis: dict[str, Any]) -> bool:
        """Store it, moving a new case to ``investigating``. False if the case was stopped."""

    def add_evidence(self, case_id: str, type: str, **fields: Any) -> str: ...

    def evidence_list(self, case_id: str, type: str | None = None) -> list[dict[str, Any]]: ...

    def evidence(self, case_id: str, evidence_id: str) -> dict[str, Any]: ...

    def scenario(self, case_id: str) -> Scenario:
        """For a test run, and nothing else: it holds the answer."""

    def set_scenario(self, flags: list[str], stopped: list[str]) -> None: ...

    def reporter(self, case_id: str) -> str | None: ...

    def requests(self, case_id: str) -> list[dict[str, Any]]: ...

    def from_test_runs(self, request_ids: list[str]) -> set[str]:
        """Those of these requests that a test run of any case made."""

    def add_requests(self, case_id: str, requests: list[dict[str, Any]]) -> None: ...

    def add_waited(self, case_id: str, seconds: float) -> None: ...

    def record_event(
        self,
        case_id: str,
        role: str | None,
        tool: str,
        input_ref: str,
        output_ref: str | None,
        duration_ms: int,
        kind: str = "tool_call",
    ) -> None: ...

    def stop(self, case_id: str | None = None) -> list[str]:
        """The kill switch: one case, or every case. Returns those it stopped."""
