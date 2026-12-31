"""Where test runs happen, and what can be run there."""

from collections.abc import Mapping
from dataclasses import dataclass

from rootproof.connectors.browser import Browser
from rootproof.connectors.test_environment import CauseSwitches, Environment
from rootproof.core.reproduce.runner import Journey


@dataclass(frozen=True)
class Testbed:
    journeys: Mapping[str, Journey]
    environment: Environment
    browser: Browser
    run_limit_s: float = 300  # a run that takes longer ends in error
    wait_s: float = 60  # for another run's turn
    switches: CauseSwitches | None = None
