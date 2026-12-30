"""Runs a journey: a turn with the environment, a reset, and a fresh browser.

The journeys themselves, the environment and the browser are passed in, so nothing here knows
which app is being tested or which tools drive it.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from rootproof.connectors.browser import Browser, BrowserFailure, SeenRequest
from rootproof.connectors.test_environment import Environment, EnvironmentFailure


class JourneyFailed(RuntimeError):
    """The app did not do what the journey needs. Its message is reported, so no personal data."""


@dataclass
class Progress:
    """What a journey has done so far. It is kept even if the journey then breaks."""

    current: str = "start"
    order_id: str | None = None
    order_request_id: str | None = None
    readings: dict[str, int] = field(default_factory=dict)  # amounts, in paise

    def step(self, name: str) -> None:
        self.current = name


@dataclass(frozen=True)
class Journey:
    name: str
    # The values each parameter may take. The first is the default.
    allowed: Mapping[str, Sequence[Any]]
    steps: Callable[[Any, Mapping[str, Any], Progress], None]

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
    result: str = "error"  # "pass" or "error"
    reason: str | None = None
    order_id: str | None = None
    requests: list[dict[str, Any]] = field(default_factory=list)
    readings: dict[str, int] = field(default_factory=dict)
    environment: str | None = None
    app_version: str | None = None


def run_journey(
    journey: Journey,
    environment: Environment,
    browser: Browser,
    params: Mapping[str, Any] | None = None,
    wait_s: float = 180,
) -> Result:
    values = journey.values(params or {})
    result = Result(journey.name, values)
    progress = Progress()
    seen: list[SeenRequest] = []
    try:
        with environment.run(wait_s=wait_s) as turn:
            done = turn.reset(payment=values.get("payment", "succeed"))
            result.environment, result.app_version = done.environment, done.app_version
            with browser.session(values["device"]) as session:
                seen = session.requests
                journey.steps(session.page, values, progress)
            turn.check()  # without the lock to the end, another run may have changed the data
        result.result = "pass"
    except (EnvironmentFailure, BrowserFailure) as failure:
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
