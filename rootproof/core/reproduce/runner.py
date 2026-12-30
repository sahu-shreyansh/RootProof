"""Runs a journey: a turn with the environment, a reset, and a fresh browser.

The journeys themselves, the environment and the browser are passed in, so nothing here knows
which app is being tested or which tools drive it.
"""

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from rootproof.connectors.browser import Browser, BrowserFailure, SeenRequest
from rootproof.connectors.test_environment import Environment, EnvironmentFailure, Scenario
from rootproof.core.reproduce.assertions import Assertion, Verdict


class JourneyFailed(RuntimeError):
    """The app did not do what the journey needs. Its message is reported, so no personal data."""


class Halted(Exception):
    """The run was ended from outside. Its message is reported."""


class Concluded(Exception):
    """The assertion has its verdict, so the journey goes no further."""

    def __init__(self, verdict: Verdict) -> None:
        super().__init__()
        self.verdict = verdict


@dataclass
class Progress:
    """What a journey has done so far. It is kept even if the journey then breaks."""

    assertion: Assertion | None = None
    current: str = "start"
    order_id: str | None = None
    order_request_id: str | None = None
    readings: dict[str, int] = field(default_factory=dict)  # amounts, in paise
    halt: Callable[[], None] = lambda: None  # raises Halted if the run has to end
    report: Callable[[str], None] = lambda step: None

    def step(self, name: str) -> None:
        self.halt()
        self.current = name
        self.report(name)

    def asks(self, check: str, of: str | None = None) -> bool:
        """Whether this is where the run's assertion is checked."""
        asked = self.assertion
        return asked is not None and (asked.check, asked.of) == (check, of)

    def conclude(self, verdict: Verdict) -> None:
        raise Concluded(verdict)


@dataclass(frozen=True)
class Journey:
    name: str
    # The values each parameter may take. The first is the default.
    allowed: Mapping[str, Sequence[Any]]
    steps: Callable[[Any, Mapping[str, Any], Progress], None]
    # The assertions it can check, as (check, of).
    checks: frozenset[tuple[str, str | None]] = frozenset()
    # For order_status: the status an order should reach, for each payment outcome. It is the
    # journey's to say, so that nobody can make up a failure by expecting the wrong one.
    statuses: Mapping[str, str] = field(default_factory=dict)

    def takes(self, assertion: Assertion, values: Mapping[str, Any]) -> None:
        """Raises ValueError unless this journey, run with ``values``, can check ``assertion``."""
        if (assertion.check, assertion.of) not in self.checks:
            of = f" of {assertion.of}" if assertion.of else ""
            raise ValueError(f"{self.name} can't check {assertion.check}{of}")
        if assertion.check == "order_status":
            right = self.statuses.get(values.get("payment"))
            if assertion.expect != right:
                raise ValueError(f"with this payment outcome, the order should reach {right}")

    def values(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """Every parameter's value for one run. Raises ValueError for anything not listed."""
        for name, value in params.items():
            if name not in self.allowed:
                raise ValueError(f"{self.name} takes no {name}")
            if value not in self.allowed[name]:
                raise ValueError(f"not a listed value of {name}")
        return {name: params.get(name, listed[0]) for name, listed in self.allowed.items()}


@dataclass
class Result:
    journey: str
    params: dict[str, Any]
    result: str = "error"  # "pass", "fail" or "error"
    reason: str | None = None
    order_id: str | None = None
    requests: list[dict[str, Any]] = field(default_factory=list)
    readings: dict[str, int] = field(default_factory=dict)
    environment: str | None = None
    app_version: str | None = None
    waited_s: float = 0  # for another run's turn


def run_journey(
    journey: Journey,
    environment: Environment,
    browser: Browser,
    params: Mapping[str, Any] | None = None,
    wait_s: float = 180,
    assertion: Assertion | None = None,
    scenario: Scenario = Scenario(),  # noqa: B008
    stopped: Callable[[], bool] = lambda: False,
    limit_s: float | None = None,
    report: Callable[[str], None] = lambda step: None,
) -> Result:
    """``scenario`` holds the answer, so it is passed to the reset and kept out of the result."""
    values = journey.values(params or {})
    if assertion:
        journey.takes(assertion, values)
    result = Result(journey.name, values)
    deadline = None

    def halt() -> None:
        if stopped():
            raise Halted("the case was stopped")
        if deadline is not None and time.monotonic() > deadline:
            raise Halted(f"the run took longer than {limit_s:g} s")

    progress = Progress(assertion, halt=halt, report=report)
    verdict = None
    seen: list[SeenRequest] = []
    try:
        asked = time.monotonic()
        with environment.run(wait_s=wait_s) as turn:
            result.waited_s = time.monotonic() - asked
            deadline = None if limit_s is None else time.monotonic() + limit_s
            halt()  # before anything is changed
            done = turn.reset(scenario, payment=values.get("payment", "succeed"))
            result.environment, result.app_version = done.environment, done.app_version
            with browser.session(values["device"]) as session:
                seen = session.requests
                try:
                    journey.steps(session.page, values, progress)
                    halt()
                except Concluded as concluded:
                    verdict = concluded.verdict
                else:
                    if assertion:
                        raise JourneyFailed("the assertion was never checked")
            halt()
            turn.check()  # without the lock to the end, another run may have changed the data
        if verdict and not verdict.passed:
            result.result, result.reason = "fail", verdict.saw
        else:
            result.result = "pass"
    except (EnvironmentFailure, BrowserFailure, Halted) as failure:
        result.reason = str(failure)
    except JourneyFailed as failure:
        result.reason = f"{progress.current}: {failure}"
    except Exception as error:
        # Only the type: the text may quote the page, which can show names and addresses.
        result.reason = f"{progress.current}: {type(error).__name__}"
    result.order_id, result.readings = progress.order_id, progress.readings
    result.requests = [
        asdict(request) | {"submitted_order": request.request_id == progress.order_request_id}
        for request in seen
    ]
    return result
