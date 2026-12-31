"""What Rootproof needs from a browser. Adapters implement it."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol


class BrowserFailure(RuntimeError):
    """The browser could not be used. A run that meets this is an error."""


# In the user agent of every browser Rootproof drives. What such a browser did is never a
# customer's doing.
TEST_RUN_MARKER = "Rootproof-TestRun"


@dataclass(frozen=True)
class SeenRequest:
    """A request the app answered with an ID, which finds it in the telemetry."""

    request_id: str
    method: str
    path: str
    status: int


class BrowserSession(Protocol):
    page: Any  # what the journey scripts drive
    requests: list[SeenRequest]


class Browser(Protocol):
    def session(self, device: str) -> AbstractContextManager[BrowserSession]:
        """A fresh browser with nothing kept from before, sized as ``device``."""
