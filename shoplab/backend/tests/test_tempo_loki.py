"""The Tempo and Loki adapter: the queries it builds and what it lets through."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fakes import NOW, request_id, trace_id

from rootproof.connectors.telemetry import TelemetryDown
from rootproof.connectors.tempo_loki import TempoLoki


@pytest.fixture(autouse=True)
def clean_state():
    """These tests don't use the shop."""


def adapter(answer) -> tuple[TempoLoki, list[httpx.URL]]:
    asked: list[httpx.URL] = []

    def handle(request):
        asked.append(request.url)
        reply = answer(request)
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    return TempoLoki("http://tempo", "http://loki", client), asked


ODD = ['x" } || { true', "a|b", ".*", "x\n", "", "req_1"]


@pytest.mark.parametrize("odd", ODD)
def test_only_values_of_a_fixed_form_go_into_a_query(odd):
    telemetry, asked = adapter(lambda r: {})
    calls = [
        lambda: telemetry.find_traces(request_ids=[odd]),
        lambda: telemetry.trace(odd),
        lambda: telemetry.logs([odd]),
    ]
    if odd not in ("req_1",):
        calls += [
            lambda: telemetry.find_traces(order_id=odd),
            lambda: telemetry.find_traces(user_id=odd),
        ]

    for call in calls:
        with pytest.raises(ValueError):
            call()

    assert asked == []


def test_the_searches_are_built_here():
    telemetry, asked = adapter(lambda r: {"traces": []})

    telemetry.find_traces(request_ids=[request_id(1), request_id(2)])
    telemetry.find_traces(order_id="o_1", user_id="u_asha", start=NOW, end=NOW + timedelta(hours=1))

    both = f'{{ span.request.id =~ "{request_id(1)}|{request_id(2)}" }}'
    assert asked[0].params["q"] == both
    assert asked[1].params["q"] == '{ span.order.id = "o_1" } && { span.user.id = "u_asha" }'
    assert int(asked[1].params["start"]) == int(NOW.timestamp())


def test_found_traces_are_newest_first_with_their_leading_zeros():
    traces = [
        {"traceID": "abc", "startTimeUnixNano": "1"},
        {"traceID": "def", "startTimeUnixNano": "2"},
    ]
    telemetry, _ = adapter(lambda r: {"traces": traces})

    found = telemetry.find_traces(order_id="o_1")

    assert found == ["def".zfill(32), "abc".zfill(32)]


def wrapped(values: dict) -> list:
    return [{"key": k, "value": {"stringValue": v}} for k, v in values.items()]


def span(name: str, attributes: dict, events: list = (), status: dict | None = None) -> dict:
    return {
        "name": name,
        "startTimeUnixNano": "1000000000",
        "endTimeUnixNano": "1005000000",
        "attributes": wrapped(attributes),
        "events": [{"name": "exception", "attributes": wrapped(e)} for e in events],
        "status": status or {},
    }


def trace_of(*spans: dict) -> dict:
    resource = {
        "service.name": "shoplab-api",
        "service.version": "0.1.0",
        "deployment.environment.name": "staging",
    }
    batch = {"resource": {"attributes": wrapped(resource)}, "scopeSpans": [{"spans": list(spans)}]}
    return {"trace": {"resourceSpans": [batch]}}


def test_a_span_keeps_only_the_chosen_attributes():
    raised = {"exception.type": "ReadTimeout", "exception.message": "timed out", "code.lineno": "9"}
    given = span(
        "POST",
        {"request.id": "r", "code.lineno": "12", "http.user_agent": "x"},
        [raised],
        {"code": "STATUS_CODE_ERROR", "message": "ReadTimeout"},
    )
    telemetry, _ = adapter(lambda r: trace_of(given))

    [made] = telemetry.trace(trace_id(1))

    assert made.attributes == {"request.id": "r"}
    assert made.exception == {"exception.type": "ReadTimeout", "exception.message": "timed out"}
    assert (made.status, made.duration_ms) == ("error", 5.0)
    assert (made.service, made.version, made.environment) == ("shoplab-api", "0.1.0", "staging")
    assert made.start == datetime(1970, 1, 1, 0, 0, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "hidden",
    [
        span("GET", {"http.url": "http://flags:8002/flags/B001"}),
        span("GET /flags/{id}", {}),
        span("x", {"db.statement": "SELECT B003"}),
        span("x", {}, [{"exception.type": "E", "exception.message": "FLAGS_URL is unset"}]),
        span("GET", {"http.url": "http://flags:8002/health"}),
        span("x", {}, status={"message": "flags: could not be read"}),
    ],
    ids=["call", "route", "flag-id", "message", "host", "log-name"],
)
def test_anything_that_speaks_of_the_switches_is_dropped(hidden):
    telemetry, _ = adapter(lambda r: trace_of(hidden, span("SELECT", {})))

    assert [s.name for s in telemetry.trace(trace_id(1))] == ["SELECT"]


@pytest.mark.parametrize("reply", [{"trace": {}}, httpx.Response(404)], ids=["empty", "404"])
def test_a_trace_that_is_not_there_has_no_spans(reply):
    telemetry, _ = adapter(lambda r: reply)

    assert telemetry.trace(trace_id(1)) == []


def stream(message: str, wanted: str, **labels: str) -> dict:
    labels = {
        "request_id": wanted,
        "service_name": "shoplab-api",
        "detected_level": "info",
    } | labels
    return {"stream": labels, "values": [["2000000000", message]]}


def test_lines_are_of_the_asked_requests_and_say_nothing_of_switches():
    mine, other = request_id(1), request_id(2)
    streams = [
        stream("order placed", mine, order_id="o_1", code_line_number="42"),
        stream("GET http://flags:8002/flags/B001", mine),
        stream("read", mine, exception_message="flag B002 is on"),
        stream("somebody else", other),
    ]
    telemetry, asked = adapter(lambda r: {"data": {"result": streams}})

    [line] = telemetry.logs([mine])

    assert (line.message, line.attributes) == ("order placed", {"order_id": "o_1"})
    assert asked[0].params["query"] == f'{{service_namespace="shoplab"}} | request_id =~ "{mine}"'


def refuse_connection(request):
    raise httpx.ConnectError("refused")


@pytest.mark.parametrize(
    "answer",
    [refuse_connection, lambda r: httpx.Response(500), lambda r: httpx.Response(200, text="oops")],
    ids=["unreachable", "500", "not-json"],
)
@pytest.mark.parametrize(
    ("backend", "ask"),
    [
        ("Tempo", lambda t: t.find_traces(order_id="o_1")),
        ("Tempo", lambda t: t.trace(trace_id(1))),
        ("Tempo", lambda t: t.versions(NOW, NOW)),
        ("Loki", lambda t: t.logs([request_id(1)])),
    ],
    ids=["search", "trace", "versions", "logs"],
)
def test_a_backend_that_fails_is_down_and_not_empty(answer, backend, ask):
    telemetry, _ = adapter(answer)

    with pytest.raises(TelemetryDown, match=backend):
        ask(telemetry)


def test_the_versions_are_listed():
    reply = {"tagValues": [{"value": "0.2.0"}, {"value": "0.1.0"}]}
    telemetry, _ = adapter(lambda r: reply)

    assert telemetry.versions(NOW, NOW) == ["0.1.0", "0.2.0"]
    assert json.dumps(telemetry.versions(NOW, NOW))


@pytest.mark.parametrize(
    ("agent", "marked"),
    [("Mozilla/5.0 Safari/537.36 Rootproof-TestRun", True), ("Mozilla/5.0 Safari/537.36", False)],
)
def test_a_test_browsers_span_is_marked_and_its_user_agent_stays_behind(agent, marked):
    given = span("POST /orders", {"request.id": "r", "http.user_agent": agent})
    given["kind"] = "SPAN_KIND_SERVER"
    telemetry, _ = adapter(lambda r: trace_of(given, span("SELECT", {})))

    made = telemetry.trace(trace_id(1))

    assert [(s.entry, s.test_client) for s in made] == [(True, marked), (False, False)]
    assert "Mozilla" not in repr(made)
