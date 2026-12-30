"""What Rootproof needs from the place it keeps cases. Adapters implement it.

A store belongs to one tenant, and masks personal data in everything it writes.
"""

from contextlib import AbstractContextManager
from typing import Any, Protocol


class StoreFailure(RuntimeError):
    """The store can't be reached. Its message is shown, so it holds no address or password."""


class LockedCase(Protocol):
    """A case that no other call can check or count against until this one lets go."""

    status: str
    spent: bool  # no tool calls or no minutes left

    def owns(self, kind: str, record_id: str) -> bool:
        """Whether the ``evidence``, ``hypothesis`` or ``challenge`` is one of this case's."""

    def count(self) -> None:
        """Take one tool call from the budget."""

    def move(self, status: str) -> None: ...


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

    def locked(self, case_id: str) -> AbstractContextManager[LockedCase]: ...

    def view(self, case_id: str) -> dict[str, Any]: ...

    def set_hypothesis(self, case_id: str, hypothesis: dict[str, Any]) -> bool:
        """Store it, moving a new case to ``investigating``. False if the case was stopped."""

    def add_evidence(self, case_id: str, type: str, **fields: Any) -> str: ...

    def evidence_list(self, case_id: str, type: str | None = None) -> list[dict[str, Any]]: ...

    def evidence(self, case_id: str, evidence_id: str) -> dict[str, Any]: ...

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
