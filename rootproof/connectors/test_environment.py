"""What Rootproof needs from the environment it runs tests in. Adapters implement it."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Scenario:
    """How the failing situation is set up. It holds the answer, so it is never logged."""

    flags: frozenset[str] = frozenset()
    stopped: frozenset[str] = frozenset()


class EnvironmentFailure(RuntimeError):
    """The environment could not be set up or reached. A run that meets this is an error."""


class RunLockBusy(EnvironmentFailure):
    pass


class RunLockLost(EnvironmentFailure):
    pass


class EnvironmentRun(Protocol):
    """One run's turn with the environment. Nobody else can reset it meanwhile."""

    def reset(self, scenario: Scenario = Scenario()) -> None:
        """Put the data back to the start, then apply the scenario."""

    def check(self) -> None:
        """Raise RunLockLost if the turn has been lost, so the results can't be trusted."""


class Environment(Protocol):
    def run(self, wait_s: float = 180) -> AbstractContextManager[EnvironmentRun]:
        """Wait for a turn, and keep it for as long as the block runs."""

    def fingerprint(self) -> dict[str, str]:
        """A digest of each part that a reset puts back."""
