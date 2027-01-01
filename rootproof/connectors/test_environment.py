"""What Rootproof needs from the environment it runs tests in. Adapters implement it."""

from collections.abc import Mapping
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


@dataclass(frozen=True)
class ResetDone:
    """What was reset, for the record of a run."""

    environment: str
    app_version: str


class EnvironmentRun(Protocol):
    """One run's turn with the environment. Nobody else can reset it meanwhile."""

    def reset(self, scenario: Scenario = Scenario(), payment: str = "succeed") -> ResetDone:
        """Put the data back to the start, then apply the scenario and the payment outcome."""

    def check(self) -> None:
        """Raise RunLockLost if the turn has been lost, so the results can't be trusted.

        It asks now, rather than going by the last renewal."""


class Environment(Protocol):
    def run(self, wait_s: float = 180) -> AbstractContextManager[EnvironmentRun]:
        """Wait for a turn, and keep it for as long as the block runs."""

    def fingerprint(self) -> dict[str, str]:
        """A digest of each part that a reset puts back."""


class CauseSwitches(Protocol):
    """The server's way to take a suspected cause away. An agent never sees it."""

    def without(self, suspect: Mapping[str, str], scenario: Scenario) -> Scenario | None:
        """``scenario`` with the suspect's cause off: the same if it is off already, and None
        if nothing here switches that suspect. It never switches anything on."""
