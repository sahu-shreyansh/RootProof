"""Traces and logs of the system under investigation.

The server builds every query from the values here. No query language crosses this interface.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


class TelemetryDown(Exception):
    """A backend did not answer. Its message is the backend's name."""


@dataclass(frozen=True)
class Span:
    trace_id: str
    service: str
    name: str
    start: datetime
    duration_ms: float
    status: str  # "ok" or "error"
    attributes: dict[str, str] = field(default_factory=dict)  # the chosen ones only
    exception: dict[str, str] | None = None
    version: str | None = None
    environment: str | None = None
    entry: bool = False  # the span the request came in on. It ends last
    test_client: bool = False  # one of Rootproof's own test browsers sent the request


@dataclass(frozen=True)
class Line:
    time: datetime
    service: str
    level: str
    message: str
    request_id: str
    trace_id: str | None = None
    attributes: dict[str, str] = field(default_factory=dict)
    version: str | None = None
    environment: str | None = None


class Telemetry(Protocol):
    def find_traces(
        self,
        *,
        request_ids: Sequence[str] = (),
        order_id: str | None = None,
        user_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 100,
    ) -> list[str]:
        """The IDs of traces that match everything given, newest first."""

    def trace(self, trace_id: str) -> list[Span]:
        """Its spans in the order they started, or none if it isn't there (yet)."""

    def logs(
        self,
        request_ids: Sequence[str],
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 1000,
    ) -> list[Line]:
        """The lines of these requests, oldest first."""

    def versions(self, start: datetime, end: datetime) -> list[str]: ...
