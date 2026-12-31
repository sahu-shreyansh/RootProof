"""The tools that read traces, logs and releases.

A case sees only its own test runs, its reporter's requests, and requests it has confirmed are
the reporter's. An ID that is somebody else's gets the same answer as one that does not exist.
"""

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from rootproof.connectors.telemetry import Line, Span, Telemetry, TelemetryDown
from rootproof.core.cases.base import CaseContext, Refused, Tool, check_not_stopped, text
from rootproof.core.cases.findings import refresh

MAX_TRACES = 20
MAX_SPANS = 200
MAX_LINES = 200
MAX_WINDOW = timedelta(hours=24)
MAX_VALUE = 2000  # of one attribute or message
LEVELS = ("debug", "info", "warning", "error", "critical")
_CANDIDATES = 100  # requests or traces looked at before the limits above

NOT_FOUND = "nothing of that ID is there for this case: a new one can take a few seconds to arrive"
_IDS = {
    "request_id": re.compile(r"req_[0-9a-f]{32}"),
    "order_id": re.compile(r"[A-Za-z0-9_-]{1,64}"),
    "trace_id": re.compile(r"[0-9a-f]{32}"),
}


@dataclass(frozen=True)
class Observability:
    telemetry: Telemetry
    wait_s: float = 10  # for what has not arrived yet
    pause: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class Request:
    """One request a case may see."""

    request_id: str
    environment: str | None = None
    trace_id: str | None = None
    user_id: str | None = None
    order_id: str | None = None
    run_id: str | None = None
    fixture: str | None = None
    confirm: bool = False  # found to be the reporter's just now, and not yet saved


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("no time zone")
    if not 2000 <= parsed.year <= 2100:  # further out, the arithmetic on it overflows
        raise ValueError("not a time telemetry can have")
    return parsed


def _window(args: Mapping[str, Any]) -> tuple[datetime | None, datetime | None]:
    if "from" not in args:
        return None, None
    return _instant(args["from"]), _instant(args["to"])


def _validate(testbed: object, args: Mapping[str, Any]) -> str | None:
    given = [name for name in _IDS if name in args]
    if len(given) > 1:
        return "give one of request_id, order_id and trace_id, or none"
    if given and not _IDS[given[0]].fullmatch(args[given[0]]):
        return f"that is not the form of a {given[0]}"
    if ("from" in args) != ("to" in args):
        return "give both from and to, or neither"
    try:
        start, end = _window(args)
    except ValueError:
        return "from and to are ISO 8601 times with a time zone"
    if start and not timedelta() < end - start <= MAX_WINDOW:
        return "the window runs forward, and covers at most 24 hours"
    return None


# Which requests


def _trace_of(spans: list[Span]) -> tuple[str | None, set[str]]:
    """The request a trace belongs to, and the users on it."""
    requests = {s.attributes["request.id"] for s in spans if "request.id" in s.attributes}
    users = {s.attributes["user.id"] for s in spans if "user.id" in s.attributes}
    return (requests.pop() if len(requests) == 1 else None), users


def _arrived(spans: list[Span]) -> bool:
    """The span a request came in on ends last, and says who sent it."""
    return any(s.entry for s in spans)


def _customers(spans: list[Span]) -> bool:
    """Whether a customer can have made it: never one of Rootproof's own test browsers."""
    return _arrived(spans) and not any(s.test_client for s in spans)


def _trace_ids(case: CaseContext, request_ids: list[str], start=None, end=None) -> list[str]:
    """The logs name a trace well before a search of the traces finds it."""
    telemetry = case.observe.telemetry
    try:
        lines = telemetry.logs(request_ids, start, end)
    except TelemetryDown:
        lines = []  # the search below still works
    named = {line.request_id: line.trace_id for line in lines if line.trace_id}
    unnamed = [i for i in request_ids if i not in named]
    found = list(dict.fromkeys(named.values()))
    if unnamed:
        found += telemetry.find_traces(request_ids=unnamed, start=start, end=end, limit=_CANDIDATES)
    return found


def _confirm(
    case: CaseContext, reporter: str, field: str, value: str, start, end
) -> list[tuple[Request, list[Span]]]:
    """The reporter's requests that an ID leads to. Waits the same for any ID that leads nowhere."""
    observe = case.observe
    deadline = time.monotonic() + observe.wait_s
    while True:
        if field == "trace_id":
            traces = [value]
        elif field == "request_id":
            traces = _trace_ids(case, [value], start, end)
        else:
            traces = observe.telemetry.find_traces(
                order_id=value, user_id=reporter, start=start, end=end
            )
        found = []
        for trace_id in traces[:_CANDIDATES]:
            spans = observe.telemetry.trace(trace_id)
            request_id, users = _trace_of(spans)
            if not request_id or users != {reporter} or not _customers(spans):
                continue
            if case.store.from_test_runs([request_id]):
                continue  # a test run signs in as the same account, and is not the customer
            request = Request(
                request_id,
                spans[0].environment,
                trace_id,
                reporter,
                next((s.attributes["order.id"] for s in spans if "order.id" in s.attributes), None),
                confirm=True,
            )
            found.append((request, spans))
        if found or time.monotonic() >= deadline:
            return found
        observe.pause(1)


def _traces_of(case: CaseContext, requests: list[Request], wait: bool) -> dict[str, list[Span]]:
    """The spans of each request that has arrived, by request ID."""
    observe = case.observe
    wanted = {r.request_id: r for r in requests}
    spans: dict[str, list[Span]] = {}
    deadline = time.monotonic() + (observe.wait_s if wait else 0)
    while True:
        missing = [i for i in wanted if i not in spans]
        known = [wanted[i].trace_id for i in missing if wanted[i].trace_id]
        unknown = [i for i in missing if not wanted[i].trace_id]
        if unknown:
            known += _trace_ids(case, unknown)
        for trace_id in known:
            found = observe.telemetry.trace(trace_id)
            request_id, _ = _trace_of(found)
            if request_id in wanted and _arrived(found):
                spans[request_id] = found
        if len(spans) == len(wanted) or time.monotonic() >= deadline:
            return spans
        observe.pause(1)


def _requests(case: CaseContext, args: Mapping[str, Any]) -> tuple[list[Request], dict, bool]:
    """The requests a query is about, the spans already fetched, and whether some were left out."""
    own = [Request(**row) for row in case.store.requests(case.case_id)]
    reporter = case.store.reporter(case.case_id)
    start, end = _window(args)
    field = next((name for name in _IDS if name in args), None)

    if field:
        value = args[field]
        mine = [r for r in own if getattr(r, field) == value]
        if not mine and field == "trace_id":
            # One of the case's own, whose trace ID has not been filled in yet.
            request_id, _ = _trace_of(case.observe.telemetry.trace(value))
            mine = [r for r in own if r.request_id == request_id]
        if mine:
            return mine[:_CANDIDATES], {}, len(mine) > _CANDIDATES
        found = _confirm(case, reporter, field, value, start, end) if reporter else []
        if not found:
            raise Refused("not_found", NOT_FOUND)
        requests = [request for request, _ in found[:_CANDIDATES]]
        fetched = {request.request_id: spans for request, spans in found}
        return requests, fetched, len(found) > _CANDIDATES

    if not reporter:
        if not own:
            raise Refused("not_found", "this case has no requests yet: run a journey first")
        # The ones that placed an order first, then the newest.
        own = sorted(reversed(own), key=lambda r: r.order_id is None)
        return own[:_CANDIDATES], {}, len(own) > _CANDIDATES

    if not start:
        raise Refused("invalid", "give an ID, or from and to for the reporter's requests")
    by_id = {r.request_id: r for r in own}
    requests, spans = [], {}
    traces = case.observe.telemetry.find_traces(user_id=reporter, start=start, end=end)
    for trace_id in traces[:_CANDIDATES]:
        found = case.observe.telemetry.trace(trace_id)
        request_id, users = _trace_of(found)
        if not request_id or users != {reporter} or request_id in spans:
            continue
        if request_id not in by_id and (
            not _customers(found) or case.store.from_test_runs([request_id])
        ):
            continue
        order = next((s.attributes["order.id"] for s in found if "order.id" in s.attributes), None)
        requests.append(
            by_id.get(request_id)
            or Request(request_id, found[0].environment, trace_id, reporter, order)
        )
        spans[request_id] = found
    return requests, spans, len(traces) >= _CANDIDATES


def _short(value: str) -> str:
    return value if len(value) <= MAX_VALUE else value[:MAX_VALUE] + " ... [cut]"


def _shortened(record: Any) -> Any:
    if isinstance(record, str):
        return _short(record)
    if isinstance(record, dict):
        return {k: _shortened(v) for k, v in record.items()}
    return record


def _span(span: Span) -> dict[str, Any]:
    shown = asdict(span)
    del shown["trace_id"], shown["version"], shown["environment"]
    del shown["entry"], shown["test_client"]
    shown["start"] = span.start.isoformat()
    return _shortened(shown)


def _line(line: Line) -> dict[str, Any]:
    shown = asdict(line)
    del shown["request_id"], shown["version"], shown["environment"]
    shown["time"] = line.time.isoformat()
    return _shortened(shown)


def _save(case: CaseContext, records: list[tuple[str, Request, dict]]) -> list[str]:
    """Keep the confirmed requests, fill in trace IDs and save the evidence, all or nothing."""
    ids = []
    with case.store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        for type_, request, evidence in records:
            if request.confirm:
                locked.add_requests(
                    [
                        {
                            "request_id": request.request_id,
                            "trace_id": request.trace_id,
                            "user_id": request.user_id,
                            "order_id": request.order_id,
                            "environment": request.environment,
                        }
                    ]
                )
            elif evidence.get("content", {}).get("trace_id"):
                locked.fill_trace(request.request_id, evidence["content"]["trace_id"])
            ids.append(
                locked.add_evidence(
                    type_,
                    run_id=request.run_id,
                    request_id=request.request_id,
                    fixture=request.fixture,
                    **evidence,
                )
            )
        refresh(locked)
    return ids


def _traces(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    requests, spans, more = _requests(case, args)
    start, end = _window(args)
    missing = [r for r in requests if r.request_id not in spans]
    if missing:
        spans |= _traces_of(case, missing[: MAX_TRACES + 1], wait=True)
    arrived = [r for r in requests if r.request_id in spans]
    if start:
        arrived = [r for r in arrived if start <= spans[r.request_id][0].start <= end]

    records, shown, left = [], [], MAX_SPANS
    left_out = more or len(arrived) > MAX_TRACES or len(missing) > MAX_TRACES + 1
    cut = {"traces": left_out, "spans": False}
    for request in arrived[:MAX_TRACES]:
        found = spans[request.request_id]
        kept = found[:left]
        cut["spans"] = cut["spans"] or len(kept) < len(found)
        if not kept:
            continue
        left -= len(kept)
        errors = sum(s.status == "error" for s in kept)
        content = {
            "trace_id": found[0].trace_id,
            "request_id": request.request_id,
            "spans": [_span(s) for s in kept],
        }
        evidence = {
            "summary": f"{found[0].name}: {len(kept)} spans, {errors} with an error",
            "content": content,
            "app_version": found[0].version,
            "environment": request.environment or found[0].environment,
        }
        records.append(("trace", request, evidence))
        shown.append(content)

    ids = _save(case, records)
    waiting = [r.request_id for r in missing[:MAX_TRACES] if r.request_id not in spans]
    result = {
        "traces": [
            {
                "evidence_id": evidence_id,
                "trace_id": content["trace_id"],
                "request_id": content["request_id"],
                "untrusted": {"spans": content["spans"]},
            }
            for evidence_id, content in zip(ids, shown, strict=True)
        ],
        "evidence_ids": ids,
        "cut": cut,
    }
    if waiting:
        result["not_there_yet"] = waiting
    if not ids and not waiting:
        result["note"] = "no request of this case is in that window"
    return result, ",".join(ids) or None


def _matches(line: dict, args: Mapping[str, Any]) -> bool:
    if "level" in args and line["level"] != args["level"]:
        return False
    if "contains" not in args:
        return True
    said = [line["message"], *line["attributes"].values()]
    return any(args["contains"].lower() in value.lower() for value in said)


def _logs(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    requests, _, more = _requests(case, args)
    observe = case.observe
    start, end = _window(args)
    by_id = {r.request_id: r for r in requests}
    deadline = time.monotonic() + (observe.wait_s if "request_id" in args else 0)
    while True:
        lines = observe.telemetry.logs(list(by_id), start, end)
        if lines or time.monotonic() >= deadline:
            break
        observe.pause(1)

    # Masked first, so that asking for a name or an address finds out nothing.
    shown = [(line, case.mask(_line(line))) for line in lines]
    matching = [(line, seen) for line, seen in shown if _matches(seen, args)]
    cut = more or len(matching) > MAX_LINES or len(lines) >= 1000
    groups: dict[str, list] = {}
    for line, seen in matching[:MAX_LINES]:
        groups.setdefault(line.request_id, []).append((line, seen))

    records, contents = [], []
    for request_id, group in groups.items():
        first = group[0][0]
        errors = sum(line.level in ("error", "critical") for line, _ in group)
        content = {"request_id": request_id, "lines": [seen for _, seen in group]}
        evidence = {
            "summary": f"{len(group)} log lines, {errors} errors",
            "content": content,
            "app_version": first.version,
            "environment": by_id[request_id].environment or first.environment,
        }
        records.append(("log", by_id[request_id], evidence))
        contents.append(content)

    ids = _save(case, records)
    result = {
        "logs": [
            {
                "evidence_id": evidence_id,
                "request_id": content["request_id"],
                "untrusted": {"lines": content["lines"]},
            }
            for evidence_id, content in zip(ids, contents, strict=True)
        ],
        "evidence_ids": ids,
        "cut": {"lines": cut},
    }
    if not by_id:
        result["note"] = "no request of this case is in that window"
    elif not lines:
        result["not_there_yet"] = list(by_id)[:MAX_TRACES]
    elif not ids:
        result["note"] = "no line of these requests matches"
    return result, ",".join(ids) or None


def _release(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    when = _instant(args["time"])
    around = timedelta(hours=1)
    versions = case.observe.telemetry.versions(when - around, when + around)
    with case.store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        evidence_id = locked.add_evidence(
            "trace",
            summary=f"releases seen around {when.isoformat()}: {', '.join(versions) or 'none'}",
            content={"time": when.isoformat(), "versions": versions},
        )
    return {"versions": versions, "evidence_ids": [evidence_id]}, evidence_id


def _reachable(handler):
    """A backend that is down is said to be, and never looks like an empty answer."""

    def run(case: CaseContext, args: Mapping[str, Any]):
        try:
            return handler(case, args)
        except TelemetryDown as down:
            raise Refused(
                "unavailable", f"{down} did not answer, so nothing is known: try again later"
            ) from None

    return run


def _validate_time(testbed: object, args: Mapping[str, Any]) -> str | None:
    try:
        _instant(args["time"])
    except ValueError:
        return "time is an ISO 8601 time with a time zone"
    return None


_QUERY = {
    "request_id": text("A request of this case or of its reporter", 100),
    "order_id": text("An order", 100),
    "trace_id": text("A trace", 100),
    "from": text("Start of a window of at most 24 hours, ISO 8601 with a time zone", 40),
    "to": text("End of the window", 40),
}
_STATES = frozenset({"investigating"})

TOOLS = (
    Tool(
        "traces_query",
        "The traces of one request, order or trace ID, or of the case's requests. At most 20 "
        "traces and 200 spans. `not_there_yet` lists requests whose trace may still arrive.",
        _reachable(_traces),
        inputs=_QUERY,
        states=_STATES,
        validate=_validate,
    ),
    Tool(
        "logs_query",
        "The log lines of the same requests, by the same IDs or window. At most 200 lines.",
        _reachable(_logs),
        inputs=_QUERY
        | {
            "level": {"type": "string", "enum": list(LEVELS)},
            "contains": text("Only lines holding this plain text", 200),
        },
        states=_STATES,
        validate=_validate,
    ),
    Tool(
        "release_at",
        "The release versions seen within an hour of a time.",
        _reachable(_release),
        inputs={"time": text("ISO 8601 with a time zone", 40)},
        required=("time",),
        states=_STATES,
        validate=_validate_time,
    ),
)
