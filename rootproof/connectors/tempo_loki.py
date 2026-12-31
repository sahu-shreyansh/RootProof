"""ShopLab's traces in Tempo and its logs in Loki.

Only values that fit a fixed form are ever put in a query.
"""

import json
import os
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx

from rootproof.connectors.browser import TEST_RUN_MARKER
from rootproof.connectors.telemetry import Line, Span, TelemetryDown

TEMPO_URL = "http://localhost:3200"
LOKI_URL = "http://localhost:3100"

_REQUEST = re.compile(r"req_[0-9a-f]{32}")
_TRACE = re.compile(r"[0-9a-f]{1,32}")
_VALUE = re.compile(r"[A-Za-z0-9_-]{1,64}")

# What of a span or a log line is passed on. Anything else stays behind, code line numbers too.
_SPAN_ATTRIBUTES = (
    "http.method",
    "http.route",
    "http.target",
    "http.status_code",
    "db.system",
    "db.statement",
    "net.peer.name",
    "request.id",
    "order.id",
    "user.id",
)
_LINE_ATTRIBUTES = (
    "order_id",
    "user_id",
    "http_method",
    "http_path",
    "http_status",
    "duration_ms",
    "job_id",
    "exception_type",
    "exception_message",
    "exception_stacktrace",
)
_EXCEPTION = ("exception.type", "exception.message", "exception.stacktrace")

# The shop keeps its switches out of telemetry. Anything that still speaks of them is dropped.
_HIDDEN = re.compile(r":8002\b|\bflags:|/flags\b|\bB\d{3}\b|FLAGS?_URL|FLAG_SERVICE")

_ENTRY_SERVICE = "shoplab-api"  # what a browser talks to
_LOOK_BACK = timedelta(days=6)  # Tempo searches a week at most


def _checked(pattern: re.Pattern, value: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError("not a value that may go into a query")
    return value


def _value(wrapped: dict) -> str:
    value = next(iter(wrapped.values()), "")
    return value if isinstance(value, str) else json.dumps(value)


def _attributes(listed: list[dict]) -> dict[str, str]:
    return {a["key"]: _value(a.get("value", {})) for a in listed}


def _time(nanoseconds: str) -> datetime:
    return datetime.fromtimestamp(int(nanoseconds) / 1e9, UTC)


class TempoLoki:
    def __init__(
        self,
        tempo: str | None = None,
        loki: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.tempo = tempo or os.environ.get("TEMPO_URL") or TEMPO_URL
        self.loki = loki or os.environ.get("LOKI_URL") or LOKI_URL
        self.client = client or httpx.Client(timeout=15)

    def _get(self, name: str, url: str, params: dict | None = None) -> dict:
        try:
            response = self.client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError):
            raise TelemetryDown(name) from None

    @staticmethod
    def _window(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
        now = datetime.now(UTC)
        return start or now - _LOOK_BACK, end or now + timedelta(minutes=5)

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
        wanted = []
        if request_ids:
            one_of = "|".join(_checked(_REQUEST, i) for i in request_ids)
            wanted.append(f'{{ span.request.id =~ "{one_of}" }}')
        if order_id is not None:
            wanted.append(f'{{ span.order.id = "{_checked(_VALUE, order_id)}" }}')
        if user_id is not None:
            wanted.append(f'{{ span.user.id = "{_checked(_VALUE, user_id)}" }}')
        if not wanted:
            raise ValueError("a search needs something to look for")
        start, end = self._window(start, end)
        found = self._get(
            "Tempo",
            f"{self.tempo}/api/search",
            {
                "q": " && ".join(wanted),
                "start": int(start.timestamp()),
                "end": int(end.timestamp()) + 1,
                "limit": limit,
            },
        )
        traces = sorted(
            found.get("traces") or [],
            key=lambda t: int(t.get("startTimeUnixNano", 0)),
            reverse=True,
        )
        return [t["traceID"].zfill(32) for t in traces]  # Tempo drops leading zeros

    def trace(self, trace_id: str) -> list[Span]:
        url = f"{self.tempo}/api/v2/traces/{_checked(_TRACE, trace_id)}"
        try:
            response = self.client.get(url)
            if response.status_code == 404:
                return []
            response.raise_for_status()
            batches = response.json().get("trace", {}).get("resourceSpans", [])
        except (httpx.HTTPError, ValueError):
            raise TelemetryDown("Tempo") from None
        spans = []
        for batch in batches:
            resource = _attributes(batch.get("resource", {}).get("attributes", []))
            for scope in batch.get("scopeSpans", []):
                spans += [self._span(trace_id, resource, s) for s in scope.get("spans", [])]
        return sorted((s for s in spans if s), key=lambda s: s.start)

    @staticmethod
    def _span(trace_id: str, resource: dict, given: dict) -> Span | None:
        attributes = _attributes(given.get("attributes", []))
        events = [_attributes(e.get("attributes", [])) for e in given.get("events", [])]
        raised = next((e for e in events if "exception.type" in e), None)
        status = given.get("status", {})
        everything = [given.get("name", ""), status.get("message", ""), *attributes.values()]
        everything += [value for event in events for value in event.values()]
        if _HIDDEN.search("\n".join(everything)):
            return None
        start = _time(given["startTimeUnixNano"])
        return Span(
            trace_id=trace_id,
            service=resource.get("service.name", ""),
            name=given.get("name", ""),
            start=start,
            duration_ms=round((_time(given["endTimeUnixNano"]) - start).total_seconds() * 1000, 1),
            status="error" if status.get("code") == "STATUS_CODE_ERROR" else "ok",
            attributes={k: attributes[k] for k in _SPAN_ATTRIBUTES if k in attributes},
            exception=raised and {k: raised[k] for k in _EXCEPTION if k in raised},
            version=resource.get("service.version"),
            environment=resource.get("deployment.environment.name"),
            entry=given.get("kind") == "SPAN_KIND_SERVER"
            and resource.get("service.name") == _ENTRY_SERVICE,
            test_client=TEST_RUN_MARKER in attributes.get("http.user_agent", ""),
        )

    def logs(
        self,
        request_ids: Sequence[str],
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 1000,
    ) -> list[Line]:
        if not request_ids:
            return []
        one_of = "|".join(_checked(_REQUEST, i) for i in request_ids)
        start, end = self._window(start, end)
        found = self._get(
            "Loki",
            f"{self.loki}/loki/api/v1/query_range",
            {
                "query": f'{{service_namespace="shoplab"}} | request_id =~ "{one_of}"',
                "start": int(start.timestamp() * 1e9),
                "end": int(end.timestamp() * 1e9),
                "limit": limit,
                "direction": "forward",
            },
        )
        lines = []
        for stream in found.get("data", {}).get("result", []):
            labels = stream.get("stream", {})
            for nanoseconds, message, *_ in stream.get("values", []):
                said = [message, *(labels.get(k, "") for k in _LINE_ATTRIBUTES)]
                said.append(labels.get("scope_name", ""))
                if labels.get("request_id") not in request_ids or _HIDDEN.search("\n".join(said)):
                    continue
                lines.append(
                    Line(
                        time=_time(nanoseconds),
                        service=labels.get("service_name", ""),
                        level=labels.get("detected_level", "unknown"),
                        message=message,
                        request_id=labels["request_id"],
                        trace_id=labels.get("trace_id"),
                        attributes={k: labels[k] for k in _LINE_ATTRIBUTES if k in labels},
                        version=labels.get("service_version"),
                        environment=labels.get("deployment_environment_name"),
                    )
                )
        return sorted(lines, key=lambda line: line.time)

    def versions(self, start: datetime, end: datetime) -> list[str]:
        found = self._get(
            "Tempo",
            f"{self.tempo}/api/v2/search/tag/resource.service.version/values",
            {
                "q": '{ resource.service.namespace = "shoplab" }',
                "start": int(start.timestamp()),
                "end": int(end.timestamp()) + 1,
            },
        )
        return sorted(tag["value"] for tag in found.get("tagValues", []))
