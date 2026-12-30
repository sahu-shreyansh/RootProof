"""Each assertion on the running stack. Run by `make journeys`.

The five records in shoplab/bugs/ are run as written: with their flag off they pass, and with
it on they fail. Each run resets the shop, so everything in its data is lost.

The five runs with a flag on come first in this file, and the last test reads their traces and
logs in one go. By then the telemetry has had the other tests' time to arrive.
"""

import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from rootproof.connectors.playwright_browser import PlaywrightBrowser
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import Scenario
from rootproof.core.reproduce.assertions import Assertion
from rootproof.core.reproduce.runner import run_journey
from rootproof.journeys.shoplab import JOURNEYS

ROOT = Path(__file__).parents[2]
RECORDS = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "shoplab/bugs").glob("B*.yaml"))]
FLAG_ID = re.compile(r"\bB00\d\b")
CREATED = {"check": "order_created"}


class Tampered(PlaywrightBrowser):
    """A browser whose page runs ``script`` first, to make things go wrong."""

    def __init__(self, script: str) -> None:
        super().__init__()
        self.script = script

    @contextmanager
    def session(self, device):
        with super().session(device) as session:
            session.page.add_init_script(f"const real = window.fetch;\n{self.script}")
            yield session


def on_order(change: str) -> Tampered:
    """Change the request that places the order, or do something just before it."""
    return Tampered(f"""
window.fetch = async (url, init) => {{
  if (String(url) === "/api/orders" && init?.method === "POST") {{ {change} }}
  return real(url, init);
}};""")


@pytest.fixture(scope="module", autouse=True)
def leave_the_shop_as_it_started():
    yield
    with ShopLabEnvironment().run() as turn:
        turn.reset()


def run(journey, assertion, params=None, flags=(), browser=None):
    return run_journey(
        JOURNEYS[journey],
        ShopLabEnvironment(),
        browser or PlaywrightBrowser(),
        params or {},
        assertion=Assertion.parse(assertion),
        scenario=Scenario(flags=frozenset(flags)),
    )


def http(url: str):
    with urllib.request.urlopen(url, timeout=20) as response:  # noqa: S310
        return response.read().decode()


def wait_for(read):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if found := read():
            return found
        time.sleep(2)
    raise AssertionError("it never arrived")


def traces_of(request_ids) -> list[str]:
    def trace(request_id):
        query = urllib.parse.urlencode({"q": f'{{ span.request.id = "{request_id}" }}'})
        found = json.loads(http(f"http://localhost:3200/api/search?{query}")).get("traces")
        return found and http(f"http://localhost:3200/api/v2/traces/{found[0]['traceID']}")

    return [wait_for(lambda id=id: trace(id)) for id in request_ids]


def loki_since(started: datetime) -> str:
    """Everything Loki holds since ``started``, however many pages that takes."""
    pages, start, limit = [], int(started.timestamp() * 1e9), 5000
    while True:
        query = {
            "query": '{service_namespace="shoplab"}',
            "start": str(start),
            "limit": str(limit),
            "direction": "forward",
        }
        url = f"http://localhost:3100/loki/api/v1/query_range?{urllib.parse.urlencode(query)}"
        pages.append(http(url))
        streams = json.loads(pages[-1])["data"]["result"]
        times = [int(value[0]) for stream in streams for value in stream["values"]]
        if len(times) < limit:
            return "".join(pages)
        start = max(max(times), start + 1)


def printed_since(started: datetime) -> str:
    """What the containers printed since ``started``."""
    command = ["docker", "compose", "logs", "--no-color", "--since", started.isoformat()]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout


# What each run with a flag on did, for the telemetry test at the end.
flagged: dict[str, tuple[datetime, list[dict]]] = {}


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["id"])
def test_a_records_assertion_fails_with_its_flag_on_and_its_result_does_not_name_it(record):
    trigger = record["trigger"]
    started = datetime.now(UTC)
    result = run(
        trigger["journey"], record["assertion"], trigger["params"], [record["switch"]["flag"]]
    )
    flagged[record["id"]] = (started, result.requests)

    assert result.result == "fail", result.reason
    assert not FLAG_ID.search(json.dumps(asdict(result)))


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["id"])
def test_a_records_assertion_passes_with_its_flag_off(record):
    trigger = record["trigger"]
    result = run(trigger["journey"], record["assertion"], trigger["params"])
    assert (result.result, result.reason) == ("pass", None)


def test_a_refused_order_with_valid_details_is_a_failure():
    browser = on_order('init.body = init.body.replace("12 Lake Road, Pune", "x");')
    result = run("checkout", CREATED, browser=browser)

    assert result.result == "fail", result.reason
    assert "422" in result.reason


@pytest.mark.parametrize(
    "change",
    [
        'init.credentials = "omit";',
        'await real("/api/cart/items/p_mug", { method: "DELETE" });',
    ],
    ids=["signed-out", "empty-cart"],
)
def test_a_refusal_that_is_the_scripts_fault_is_an_error(change):
    result = run("checkout", CREATED, browser=on_order(change))

    assert result.result == "error", result.reason
    assert re.search("HTTP (401|409)", result.reason)


class Dropped(PlaywrightBrowser):
    """The connection drops when the order is sent."""

    @contextmanager
    def session(self, device):
        with super().session(device) as session:
            session.page.route(
                "**/api/orders",
                lambda r: r.abort() if r.request.method == "POST" else r.continue_(),
            )
            yield session


def test_an_order_that_gets_no_answer_and_is_not_made_is_a_failure():
    result = run("checkout", CREATED, browser=Dropped())
    assert result.result == "fail", result.reason


def test_a_script_that_breaks_before_submitting_is_an_error():
    result = run("checkout", CREATED, browser=on_order('throw new TypeError("never sent");'))
    assert result.result == "error", result.reason


def test_an_unexpected_page_is_an_error():
    browser = Tampered("""
window.fetch = async (url, init) =>
  String(url) === "/api/cart" && !init?.method
    ? new Response('{"detail": "Something broke."}', { status: 500 })
    : real(url, init);""")
    result = run("checkout", {"check": "element_enabled", "of": "Place order"}, browser=browser)
    assert result.result == "error", result.reason


def test_the_button_is_checked_after_a_slow_page_has_loaded():
    browser = Tampered("""
window.fetch = async (url, init) => {
  if (String(url) === "/api/cart" && !init?.method) await new Promise((r) => setTimeout(r, 3000));
  return real(url, init);
};""")
    result = run("checkout", {"check": "element_enabled", "of": "Place order"}, browser=browser)
    assert (result.result, result.reason) == ("pass", None)


def test_no_trace_or_log_of_the_runs_with_a_flag_on_names_a_flag():
    """The telemetry an investigator would read."""
    assert sorted(flagged) == [r["id"] for r in RECORDS], "run the whole file, not this test alone"
    started = min(when for when, _ in flagged.values())
    wanted, last = [], []
    for _, requests in flagged.values():
        api = [r for r in requests if r["path"].startswith("/api/")]
        wanted += [api[-1]["request_id"]] + [r["request_id"] for r in api if r["submitted_order"]]
        last.append(api[-1]["request_id"])

    traces = traces_of(wanted)
    # The search reaches every run's lines.
    loki = wait_for(lambda: (text := loki_since(started)) and all(i in text for i in last) and text)
    found = {"traces": "".join(traces), "Loki": loki, "containers": printed_since(started)}
    named = [what for what, text in found.items() if FLAG_ID.search(text)]
    assert not named
