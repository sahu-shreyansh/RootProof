"""Telemetry and code that are pretended, for tests of the tools."""

from datetime import UTC, datetime, timedelta

from rootproof.connectors.code import Function
from rootproof.connectors.telemetry import Line, Span, TelemetryDown

NOW = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)


def request_id(n: int) -> str:
    return f"req_{n:032x}"


def trace_id(n: int) -> str:
    return f"{n:032x}"


class FakeTelemetry:
    def __init__(self) -> None:
        self.traces: dict[str, list[Span]] = {}
        self.lines: list[Line] = []
        self.releases = ["9.9"]
        self.down: set[str] = set()
        self.searches: list[dict] = []
        self.log_requests: list[list[str]] = []
        self.search_lags = False  # a new trace can be fetched by ID before a search finds it

    def add(
        self,
        n: int,
        user: str | None = None,
        order: str | None = None,
        spans: int = 1,
        at: datetime = NOW,
        said: str = "order placed",
        level: str = "info",
        lines: int = 1,
        test_client: bool = False,
        arrived: bool = True,
        **attributes: str,
    ) -> str:
        """One request, its trace and its log lines. Returns the request ID."""
        ids = {"request.id": request_id(n)} | attributes
        ids |= {"user.id": user} if user else {}
        ids |= {"order.id": order} if order else {}
        common = {"version": "9.9", "environment": "staging"}
        self.traces[trace_id(n)] = [
            Span(
                trace_id(n),
                "api",
                "POST /orders",
                at,
                5.0,
                "ok",
                dict(ids),
                None,
                entry=arrived and i == 0,
                test_client=test_client and i == 0,
                **common,
            )
            for i in range(spans)
        ]
        self.lines += [
            Line(
                at + timedelta(milliseconds=i),
                "api",
                level,
                said,
                request_id(n),
                trace_id(n),
                {},
                **common,
            )
            for i in range(lines)
        ]
        return request_id(n)

    def _up(self, name: str) -> None:
        if name in self.down:
            raise TelemetryDown(name)

    def find_traces(
        self,
        *,
        request_ids=(),
        order_id=None,
        user_id=None,
        start=None,
        end=None,
        limit=100,
    ):
        self._up("Tempo")
        self.searches.append(
            {"request_ids": list(request_ids), "order_id": order_id, "user_id": user_id}
        )
        found = []
        for found_id, spans in {} if self.search_lags else self.traces.items():
            values = {
                key: {s.attributes.get(key) for s in spans}
                for key in ("request.id", "order.id", "user.id")
            }
            if (
                (request_ids and not values["request.id"] & set(request_ids))
                or (order_id and order_id not in values["order.id"])
                or (user_id and user_id not in values["user.id"])
                or (start and not start <= spans[0].start <= end)
            ):
                continue
            found.append((spans[0].start, found_id))
        return [found_id for _, found_id in sorted(found, reverse=True)][:limit]

    def trace(self, wanted):
        self._up("Tempo")
        return list(self.traces.get(wanted, []))

    def logs(self, request_ids, start=None, end=None, limit=1000):
        self._up("Loki")
        self.log_requests.append(list(request_ids))
        found = [
            line
            for line in self.lines
            if line.request_id in request_ids and (not start or start <= line.time <= end)
        ]
        return found[:limit]

    def versions(self, start, end):
        self._up("Tempo")
        return list(self.releases)


class FakeCode:
    def functions(self):
        return [
            Function("shop/orders.py", "place", "def place():\n    return order", "return order")
        ]

    def last_commit(self, function):
        return {"id": "a" * 40, "date": "2026-12-29"}
