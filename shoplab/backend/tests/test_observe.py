"""The tools that read traces, logs and releases: a real PostgreSQL, pretended telemetry."""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import json
from datetime import timedelta

import pytest
from fakes import NOW, FakeTelemetry, request_id, trace_id
from test_mcp import (  # noqa: F401  (the fixtures)
    HYPOTHESIS,
    MASK,
    admin,
    call,
    clean_state,
    column,
    database,
    events,
    refused,
    store,
)
from test_reproduce import RUN, Shop, everything_but_the_scenario, evidence, findings, passes

from rootproof.connectors.browser import SeenRequest
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits
from rootproof.core.cases.observe import Observability

ASHA, BEN = "u_asha", "u_ben"
AT = "2026-12-31T10:00:00+00:00"
WINDOW = {"from": "2026-12-31T09:00:00+00:00", "to": "2026-12-31T11:00:00+00:00"}
OTHER = [{"statement": "the queue is slow", "note": "nothing is queued"}]
QUERIES = ["traces_query", "logs_query"]
KINDS = {"traces_query": "traces", "logs_query": "logs"}


@pytest.fixture
def telemetry():
    return FakeTelemetry()


def open_case(store, telemetry, reporter=None, wait_s=0.0, pause=lambda s: None, shop=None):
    """A gate on a case that is being investigated."""
    observe = Observability(telemetry, wait_s=wait_s, pause=pause)
    testbed = (shop or Shop()).testbed()
    gate = Gate(store, MASK, Limits(), testbed=testbed, observe=observe)
    case_id = store.create_case("cli", "My order stays pending", reporter=reporter)
    call(gate, "case_open", case_id=case_id)
    call(gate, "case_set_hypothesis", **HYPOTHESIS)
    return gate


def a_run(store, gate, result: str, *numbers: int) -> str:
    """A test run of the case, and the requests it made."""
    made = store.add_evidence(
        gate.case_id,
        "test_run",
        content={"result": result, "test_id": "test_1"},
        environment="staging",
        app_version="9.9",
        fixture=ASHA,
    )
    store.add_requests(
        gate.case_id,
        [
            {"request_id": request_id(n), "user_id": ASHA, "environment": "staging", "run_id": made}
            for n in numbers
        ],
    )
    return made


def saved(admin) -> list[tuple]:
    query = (
        "SELECT case_id, request_id, trace_id, user_id, order_id, run_id FROM request_traces"
        " ORDER BY request_id"
    )
    return admin.execute(query).fetchall()


def found(result: dict) -> list[str]:
    return [item["request_id"] for item in result.get("traces", result.get("logs"))]


def likely(gate, *evidence_ids: str) -> str:
    made = call(
        gate,
        "hypothesis_record",
        statement="the answer is lost",
        alternatives=OTHER,
        evidence_ids=list(evidence_ids),
    )
    return made["status"]


# A run's requests


def numbered(shop: Shop) -> Shop:
    shop.browser.requests = [
        SeenRequest(request_id(1), "GET", "/api/cart", 200),
        SeenRequest(request_id(2), "POST", "/api/orders", 201),
    ]
    return shop


def test_a_runs_requests_are_saved_as_it_is_recorded(store, admin, telemetry):
    gate = open_case(store, telemetry, shop=numbered(Shop()))

    run = call(gate, "journey_run", **RUN)["run_id"]

    assert [row[1:] for row in saved(admin)] == [
        (request_id(1), None, ASHA, None, run),
        (request_id(2), None, ASHA, None, run),
    ]


def test_a_stopped_runs_requests_never_pass_for_the_reporters(store, admin, telemetry):
    shop = numbered(Shop())
    gate = open_case(store, telemetry, shop=shop)
    shop.steps = lambda page, values, progress: (
        store.stop(gate.case_id),
        passes(page, values, progress),
    )
    assert refused(gate, "journey_run", **RUN) == "stopped"
    assert [row[5] for row in saved(admin)] == ["discarded", "discarded"]

    telemetry.add(1, user=ASHA)
    other = open_case(store, telemetry, reporter=ASHA)

    assert call(other, "traces_query", **WINDOW)["traces"] == []
    assert refused(other, "traces_query", request_id=request_id(1)) == "not_found"


def test_the_trace_id_is_filled_in_once_the_trace_exists(store, admin, telemetry):
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    early = call(gate, "traces_query", request_id=request_id(1))
    assert (early["traces"], early["not_there_yet"]) == ([], [request_id(1)])
    assert saved(admin)[0][2] is None
    assert "no trace" not in json.dumps(early)

    telemetry.add(1, user=ASHA)
    late = call(gate, "traces_query", request_id=request_id(1))

    assert found(late) == [request_id(1)] and "not_there_yet" not in late
    assert saved(admin)[0][2] == trace_id(1)


@pytest.mark.parametrize("name", QUERIES)
def test_a_late_trace_is_waited_for_and_only_so_long(store, telemetry, name):
    pauses = []

    def pause(seconds):
        pauses.append(seconds)
        if len(pauses) == 2:
            telemetry.add(1, user=ASHA)

    gate = open_case(store, telemetry, wait_s=5, pause=pause)
    a_run(store, gate, "fail", 1, 2)

    result = call(gate, name, request_id=request_id(1))
    assert found(result) == [request_id(1)] and len(pauses) == 2

    gate = open_case(store, telemetry, wait_s=0.2, pause=pause)
    a_run(store, gate, "fail", 3)
    assert call(gate, name, request_id=request_id(3))["not_there_yet"] == [request_id(3)]


# Scope


def somebody_elses(telemetry) -> None:
    telemetry.add(7, user=BEN, order="o_bens")


@pytest.mark.parametrize("name", QUERIES)
@pytest.mark.parametrize("reporter", [ASHA, None])
@pytest.mark.parametrize(
    ("field", "theirs", "nobodys"),
    [
        ("request_id", request_id(7), request_id(8)),
        ("order_id", "o_bens", "o_nobodys"),
        ("trace_id", trace_id(7), trace_id(8)),
    ],
)
def test_another_customers_id_is_answered_like_one_that_does_not_exist(
    store, admin, telemetry, name, reporter, field, theirs, nobodys
):
    somebody_elses(telemetry)
    gate = open_case(store, telemetry, reporter=reporter)
    a_run(store, gate, "fail", 1)

    answers = [gate.call(name, {"agent_role": "lead", field: v}) for v in (theirs, nobodys)]

    assert answers[0] == answers[1] and answers[0][1]["code"] == "not_found"
    assert len(saved(admin)) == 1
    assert [row[1] for row in evidence(admin)] == ["test_run"]


def test_an_answer_about_an_id_takes_as_long_for_anybodys(store, telemetry):
    somebody_elses(telemetry)
    pauses = []
    gate = open_case(store, telemetry, reporter=ASHA, wait_s=0.05, pause=pauses.append)

    for wanted in (request_id(7), request_id(8)):
        pauses.clear()
        assert refused(gate, "traces_query", request_id=wanted) == "not_found"
        assert pauses  # both were waited for


@pytest.mark.parametrize("name", QUERIES)
def test_a_window_holds_only_the_reporters_own_requests(store, telemetry, name):
    gate = open_case(store, telemetry, reporter=ASHA)
    elsewhere = open_case(store, telemetry)
    a_run(store, elsewhere, "pass", 2)
    telemetry.add(1, user=ASHA)
    telemetry.add(2, user=ASHA)  # another case's test run, signed in as the same account
    telemetry.add(3, user=BEN)
    telemetry.add(4)  # nobody signed in
    telemetry.add(5, user=ASHA, at=NOW - timedelta(days=1))

    assert found(call(gate, name, **WINDOW)) == [request_id(1)]


@pytest.mark.parametrize("name", QUERIES)
def test_a_trace_that_carries_another_user_too_is_nobodys(store, telemetry, name):
    telemetry.add(1, user=ASHA, order="o_1", spans=2)
    telemetry.traces[trace_id(1)][1].attributes["user.id"] = BEN
    gate = open_case(store, telemetry, reporter=ASHA)

    assert call(gate, name, **WINDOW)[KINDS[name]] == []
    assert refused(gate, name, request_id=request_id(1)) == "not_found"


@pytest.mark.parametrize("name", QUERIES)
def test_a_case_with_no_reporter_sees_only_its_own_runs(store, telemetry, name):
    for n in (1, 2):
        telemetry.add(n, user=ASHA)
    gate = open_case(store, telemetry)
    assert refused(gate, name) == "not_found"
    a_run(store, gate, "fail", 1)

    assert found(call(gate, name)) == [request_id(1)]
    assert found(call(gate, name, **WINDOW)) == [request_id(1)]
    assert refused(gate, name, request_id=request_id(2)) == "not_found"
    assert not [s for s in telemetry.searches if s["user_id"]]


@pytest.mark.parametrize("name", QUERIES)
def test_another_cases_test_run_is_not_the_reporters(store, telemetry, name):
    elsewhere = open_case(store, telemetry)
    a_run(store, elsewhere, "fail", 1)
    telemetry.add(1, user=ASHA, order="o_1")
    gate = open_case(store, telemetry, reporter=ASHA)

    assert refused(gate, name, request_id=request_id(1)) == "not_found"
    assert refused(gate, name, order_id="o_1") == "not_found"
    assert refused(gate, name, trace_id=trace_id(1)) == "not_found"


@pytest.mark.parametrize(
    "given",
    [{"request_id": request_id(1)}, {"order_id": "o_1"}, {"trace_id": trace_id(1)}],
    ids=["request", "order", "trace"],
)
def test_the_reporters_request_is_confirmed_by_any_of_its_ids(store, admin, telemetry, given):
    telemetry.add(1, user=ASHA, order="o_1")
    gate = open_case(store, telemetry, reporter=ASHA)

    assert found(call(gate, "traces_query", **given)) == [request_id(1)]
    assert saved(admin) == [(gate.case_id, request_id(1), trace_id(1), ASHA, "o_1", None)]


# What can support a cause


@pytest.mark.parametrize("name", QUERIES)
@pytest.mark.parametrize(
    ("result", "status"), [("fail", "supported"), ("pass", "open"), ("error", "open")]
)
def test_only_a_failed_runs_telemetry_can_support_a_cause(store, telemetry, name, result, status):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry, reporter=ASHA)
    a_run(store, gate, result, 1)

    [item] = call(gate, name, request_id=request_id(1))[KINDS[name]]

    assert likely(gate, item["evidence_id"]) == status


@pytest.mark.parametrize("name", QUERIES)
def test_a_confirmed_request_can_support_a_cause_without_any_run(store, admin, telemetry, name):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry, reporter=ASHA)

    [item] = call(gate, name, request_id=request_id(1))[KINDS[name]]

    assert likely(gate, item["evidence_id"]) == "supported"
    staging = findings(admin)
    staging = column(admin, "SELECT findings -> 'staging' FROM cases WHERE findings IS NOT NULL")
    assert staging[0]["reproduction"] == "not_tried" and staging[0]["cause"] == "likely"


def test_a_request_merely_in_the_window_supports_nothing_until_confirmed(store, telemetry):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry, reporter=ASHA)
    [item] = call(gate, "traces_query", **WINDOW)["traces"]
    assert likely(gate, item["evidence_id"]) == "open"

    call(gate, "traces_query", request_id=request_id(1))

    assert likely(gate, item["evidence_id"]) == "supported"


def test_each_result_is_evidence_made_by_the_server(store, admin, telemetry):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry)
    run = a_run(store, gate, "fail", 1)

    trace = call(gate, "traces_query")["evidence_ids"]
    log = call(gate, "logs_query")["evidence_ids"]

    kept = {row[0]: row for row in evidence(admin)}
    for kind, [made] in (("trace", trace), ("log", log)):
        _, type_, version, environment, fixture, at, _, run_id, request, _ = kept[made]
        assert (type_, version, environment, fixture) == (kind, "9.9", "staging", ASHA)
        assert (run_id, request) == (run, request_id(1)) and at
    assert events(admin, gate.case_id)[-1][4] == log[0]


# Queries are the server's


ODD = [
    '" } || { resource.service.name != "',
    '{ span.user.id = "u_ben" }',
    "a|b",
    ".*",
    "=~",
    "&& true",
    "x'; --",
    "req_" + "0" * 32 + "\n",
    "} | json",
    "\\",
]


@pytest.mark.parametrize(
    ("name", "field"),
    [(n, f) for n in QUERIES for f in ("request_id", "order_id", "trace_id", "from", "to")]
    + [("logs_query", "level")],
)
def test_nothing_of_a_query_language_gets_through(store, telemetry, name, field):
    gate = open_case(store, telemetry, reporter=ASHA)

    for odd in ODD:
        given = WINDOW | {field: odd} if field in ("from", "to", "level") else {field: odd}
        assert refused(gate, name, **given) == "invalid", odd

    assert telemetry.searches == [] and telemetry.log_requests == []


@pytest.mark.parametrize("odd", ODD)
def test_a_time_for_the_release_is_only_a_time(store, telemetry, odd):
    gate = open_case(store, telemetry)

    assert refused(gate, "release_at", time=odd) == "invalid"


@pytest.mark.parametrize("odd", ODD)
def test_contains_is_plain_text_and_reaches_no_query(store, telemetry, odd):
    telemetry.add(1, user=ASHA, said="order placed")
    telemetry.add(2, user=ASHA, said=f"odd {odd} text")
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1, 2)

    result = call(gate, "logs_query", contains=odd)

    assert found(result) == [request_id(2)]
    assert [sorted(asked) for asked in telemetry.log_requests] == [[request_id(1), request_id(2)]]


def test_level_and_contains_narrow_the_lines(store, telemetry):
    telemetry.add(1, user=ASHA, said="Payment timed out", level="error")
    telemetry.add(2, user=ASHA, said="order placed")
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1, 2)

    assert found(call(gate, "logs_query", level="error")) == [request_id(1)]
    assert found(call(gate, "logs_query", contains="TIMED OUT")) == [request_id(1)]
    none = call(gate, "logs_query", contains="nothing says this")
    assert none["logs"] == [] and none["note"]


# Personal data


PERSONAL = "Nora O'Brien nora@shoplab.test +91 98765 43210 of 12 Lake Road, Pune"
SECRETS = ["Nora", "Brien", "nora@", "98765", "Lake Road"]


@pytest.mark.parametrize("name", QUERIES)
def test_personal_data_is_masked_when_saved_and_when_returned(store, admin, telemetry, name):
    telemetry.add(
        1, user=ASHA, said=PERSONAL, **{"db.statement": PERSONAL, "http.target": PERSONAL}
    )
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    result = call(gate, name)

    text = json.dumps(result) + everything_but_the_scenario(admin)
    assert "[email]" in text
    assert not any(secret in text for secret in SECRETS)


@pytest.mark.parametrize("piece", ["nora@shop", "Lake Ro", "98765"])
def test_asking_for_a_piece_of_personal_data_finds_nothing(store, telemetry, piece):
    telemetry.add(1, user=ASHA, said=PERSONAL)
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    assert call(gate, "logs_query", contains=piece)["logs"] == []


# Limits


def test_at_most_20_traces_and_it_says_so(store, telemetry):
    gate = open_case(store, telemetry)
    for n in range(25):
        telemetry.add(n, user=ASHA)
    a_run(store, gate, "fail", *range(25))

    result = call(gate, "traces_query")

    assert len(result["traces"]) == 20 and result["cut"] == {"traces": True, "spans": False}


def test_at_most_200_spans_and_it_says_so(store, telemetry):
    gate = open_case(store, telemetry)
    for n in (1, 2, 3):
        telemetry.add(n, user=ASHA, spans=90)
    a_run(store, gate, "fail", 1, 2, 3)

    result = call(gate, "traces_query")

    assert sum(len(t["untrusted"]["spans"]) for t in result["traces"]) == 200
    assert result["cut"] == {"traces": False, "spans": True}


def test_at_most_200_lines_and_it_says_so(store, telemetry):
    gate = open_case(store, telemetry)
    telemetry.add(1, user=ASHA, lines=250)
    a_run(store, gate, "fail", 1)

    result = call(gate, "logs_query")

    assert len(result["logs"][0]["untrusted"]["lines"]) == 200 and result["cut"] == {"lines": True}


@pytest.mark.parametrize("name", QUERIES)
def test_a_small_result_is_not_said_to_be_cut(store, telemetry, name):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    assert not any(call(gate, name)["cut"].values())


@pytest.mark.parametrize("name", QUERIES)
@pytest.mark.parametrize(
    "window",
    [
        {"from": AT, "to": "2027-01-01T10:00:01+00:00"},
        {"from": AT, "to": AT},
        {"from": AT, "to": "2026-12-30T10:00:00+00:00"},
        {"from": AT},
        {"to": AT},
        {"from": "2026-12-31T10:00:00", "to": "2026-12-31T11:00:00"},
    ],
    ids=["over-24h", "empty", "backwards", "no-end", "no-start", "no-zone"],
)
def test_a_window_runs_forward_for_at_most_24_hours(store, telemetry, name, window):
    gate = open_case(store, telemetry, reporter=ASHA)

    assert refused(gate, name, **window) == "invalid"


def test_24_hours_is_allowed(store, telemetry):
    gate = open_case(store, telemetry, reporter=ASHA)

    result = call(gate, "traces_query", **{"from": AT, "to": "2027-01-01T10:00:00+00:00"})

    assert result["traces"] == [] and result["note"]


def test_one_id_at_a_time(store, telemetry):
    gate = open_case(store, telemetry)

    given = {"request_id": request_id(1), "order_id": "o_1"}

    assert refused(gate, "traces_query", **given) == "invalid"


# A backend that is down


@pytest.mark.parametrize(
    ("name", "down", "given"),
    [
        ("traces_query", "Tempo", {}),
        ("traces_query", "Tempo", {"request_id": request_id(1)}),
        ("traces_query", "Tempo", WINDOW),
        ("logs_query", "Loki", {}),
        ("logs_query", "Loki", {"request_id": request_id(1)}),
        ("logs_query", "Tempo", WINDOW),
        ("release_at", "Tempo", {"time": AT}),
    ],
)
def test_a_backend_that_is_down_is_an_error_never_an_empty_answer(
    store, admin, telemetry, name, down, given
):
    telemetry.add(1, user=ASHA)
    telemetry.down = {down}
    gate = open_case(store, telemetry, reporter=ASHA if given == WINDOW else None)
    a_run(store, gate, "fail", 1)

    ok, result = gate.call(name, {"agent_role": "lead"} | given)

    assert (ok, result["code"]) == (False, "unavailable") and down in result["message"]
    assert [row[1] for row in evidence(admin)] == ["test_run"]


# Releases and stops


def test_the_releases_around_a_time_are_evidence_and_support_nothing(store, admin, telemetry):
    gate = open_case(store, telemetry)

    result = call(gate, "release_at", time=AT)

    assert result["versions"] == ["9.9"]
    assert likely(gate, *result["evidence_ids"]) == "open"


@pytest.mark.parametrize(("name", "given"), [("traces_query", {}), ("release_at", {"time": AT})])
def test_a_case_stopped_mid_query_keeps_nothing(store, admin, telemetry, name, given):
    telemetry.add(1, user=ASHA)
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)
    reads, releases = telemetry.trace, telemetry.versions
    telemetry.trace = lambda wanted: (store.stop(gate.case_id), reads(wanted))[1]
    telemetry.versions = lambda start, end: (store.stop(gate.case_id), releases(start, end))[1]

    assert refused(gate, name, **given) == "stopped"
    assert [row[1] for row in evidence(admin)] == ["test_run"]


# Rootproof's own test browsers


@pytest.mark.parametrize(
    "given",
    [{"request_id": request_id(1)}, {"order_id": "o_1"}, {"trace_id": trace_id(1)}],
    ids=["request", "order", "trace"],
)
@pytest.mark.parametrize("name", QUERIES)
def test_a_test_browsers_request_is_never_the_reporters(store, admin, telemetry, name, given):
    """Nothing in request_traces knows of it: a journey by hand, or a server that died."""
    telemetry.add(1, user=ASHA, order="o_1", spans=2, test_client=True)
    gate = open_case(store, telemetry, reporter=ASHA)

    assert refused(gate, name, **given) == "not_found"
    assert call(gate, name, **WINDOW)[KINDS[name]] == []
    assert saved(admin) == []


@pytest.mark.parametrize("name", QUERIES)
def test_a_trace_still_without_its_entry_span_confirms_nothing(store, telemetry, name):
    """The entry span carries the user agent, and arrives last."""
    telemetry.add(1, user=ASHA, arrived=False)
    gate = open_case(store, telemetry, reporter=ASHA)

    assert refused(gate, name, request_id=request_id(1)) == "not_found"


def test_a_cases_own_trace_is_not_there_until_its_entry_span_is(store, admin, telemetry):
    telemetry.add(1, user=ASHA, arrived=False)
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    result = call(gate, "traces_query")

    assert (result["traces"], result["not_there_yet"]) == ([], [request_id(1)])


def test_the_mark_of_a_test_browser_is_not_returned(store, admin, telemetry):
    telemetry.add(1, user=ASHA, test_client=True)
    gate = open_case(store, telemetry)
    a_run(store, gate, "fail", 1)

    text = json.dumps(call(gate, "traces_query")) + everything_but_the_scenario(admin)

    assert "test_client" not in text and "entry" not in text


# The trace ID comes from the logs


@pytest.mark.parametrize("reporter", [ASHA, None])
def test_a_trace_the_search_has_not_reached_yet_is_found_by_its_logs(store, telemetry, reporter):
    telemetry.add(1, user=ASHA)
    telemetry.search_lags = True
    gate = open_case(store, telemetry, reporter=reporter)
    if not reporter:
        a_run(store, gate, "fail", 1)

    assert found(call(gate, "traces_query", request_id=request_id(1))) == [request_id(1)]


@pytest.mark.parametrize("why", ["loki-down", "no-lines"])
def test_without_the_logs_the_search_still_finds_it(store, telemetry, why):
    telemetry.add(1, user=ASHA)
    if why == "loki-down":
        telemetry.down = {"Loki"}
    else:
        telemetry.lines = []
    gate = open_case(store, telemetry, reporter=ASHA)

    assert found(call(gate, "traces_query", request_id=request_id(1))) == [request_id(1)]


def test_the_users_on_the_trace_are_checked_whatever_the_logs_say(store, telemetry):
    telemetry.add(1, user=BEN)
    telemetry.search_lags = True
    gate = open_case(store, telemetry, reporter=ASHA)

    assert refused(gate, "traces_query", request_id=request_id(1)) == "not_found"


# Times at the ends of the calendar


@pytest.mark.parametrize(
    "when", ["0001-01-01T00:00:00+00:00", "9999-12-31T23:59:59+00:00"], ids=["first", "last"]
)
@pytest.mark.parametrize("name", [*QUERIES, "release_at"])
def test_a_time_at_the_end_of_the_calendar_is_invalid(store, telemetry, name, when):
    gate = open_case(store, telemetry, reporter=ASHA)
    given = {"time": when} if name == "release_at" else {"from": when, "to": when}
    if name != "release_at":
        end = "0001-01-01T01:00:00+00:00" if when.startswith("0001") else when
        start = when if when.startswith("0001") else "9999-12-31T23:00:00+00:00"
        given = {"from": start, "to": end}

    assert refused(gate, name, **given) == "invalid"
