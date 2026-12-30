"""Assertions: how each is judged, and how a run turns a verdict into its result."""

import json
import re
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml
from conftest import flags_client, sign_in
from fastapi.testclient import TestClient
from shoplab.api.main import app as api_app
from shoplab.common import seed
from test_runner import FakeBrowser, FakeEnvironment

from rootproof.apps import cli
from rootproof.connectors.test_environment import RunLockLost, Scenario
from rootproof.core.reproduce.assertions import (
    Assertion,
    Verdict,
    judge_amount,
    judge_created,
    judge_enabled,
    judge_status,
)
from rootproof.core.reproduce.runner import Journey, JourneyFailed, Result, run_journey
from rootproof.journeys.shoplab import JOURNEYS, fixtures

ROOT = Path(__file__).parents[3]
RECORDS = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "shoplab/bugs").glob("B*.yaml"))]

PENDING = Assertion.parse(
    {"check": "order_status", "expect": "payment_failed", "fails_when": "pending", "within_s": 30}
)
UNDISCOUNTED = Assertion.parse(
    {"check": "amount_equals", "of": "checkout_total", "fails_when": "undiscounted"}
)
WRONG = Assertion.parse(
    {"check": "amount_equals", "of": "cart_total", "fails_when": "wrong_amount"}
)
CREATED = Assertion.parse({"check": "order_created"})
ENABLED = Assertion.parse({"check": "element_enabled", "of": "Place order"})


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["id"])
def test_each_record_can_be_run_as_written(record):
    journey = JOURNEYS[record["trigger"]["journey"]]
    assertion = Assertion.parse(record["assertion"])
    journey.takes(assertion, journey.values(record["trigger"]["params"]))


@pytest.mark.parametrize(
    "given",
    [
        {"check": "page_text", "of": "Error"},
        {"check": "order_created", "of": "Place order"},
        {"check": "order_created", "extra": 1},
        {"check": "element_enabled"},
        {"check": "amount_equals", "of": "cart_total"},
        {"check": "amount_equals", "of": "cart_total", "fails_when": "any"},
        {"check": "order_status", "expect": "confirmed"},
        {"check": "order_status", "expect": "confirmed", "fails_when": "confirmed"},
        {"check": "order_status", "expect": "shipped", "fails_when": "pending"},
        {"check": "order_status", "expect": "confirmed", "fails_when": "pending", "within_s": 0},
    ],
)
def test_an_assertion_that_makes_no_sense_is_refused(given):
    with pytest.raises(ValueError):
        Assertion.parse(given)


@pytest.mark.parametrize(
    ("assertion", "shown", "passed"),
    [(UNDISCOUNTED, 90, True), (UNDISCOUNTED, 100, False), (WRONG, 90, True), (WRONG, 7, False)],
)
def test_an_amount(assertion, shown, passed):
    assert judge_amount(assertion, shown, right=90, undiscounted=100).passed is passed


def test_an_amount_that_is_neither_right_nor_undiscounted_is_not_the_named_failure():
    with pytest.raises(ValueError):
        judge_amount(UNDISCOUNTED, 95, right=90, undiscounted=100)


def test_an_amount_cannot_be_undiscounted_without_a_discount():
    with pytest.raises(ValueError):
        judge_amount(UNDISCOUNTED, 100, right=100, undiscounted=100)


def test_an_element_and_an_order():
    assert judge_enabled(ENABLED, True).passed
    assert not judge_enabled(ENABLED, False).passed
    assert judge_created(CREATED, 1).passed
    assert not judge_created(CREATED, 0).passed


class Shown:
    """An order page that shows each status from a given second onwards."""

    def __init__(self, *changes):
        self.changes, self.now, self.reloads = changes, 0.0, 0

    def read(self):
        return [status for at, status in self.changes if at <= self.now][-1]

    def pause(self, seconds):
        self.now += seconds

    def reload(self):
        self.reloads += 1

    def judge(self):
        return judge_status(PENDING, self.read, self.pause, self.reload, clock=lambda: self.now)


def test_the_expected_status_passes_as_soon_as_it_shows():
    page = Shown((0, "pending"), (2, "payment_failed"))
    assert page.judge().passed
    assert page.now < 3


def test_the_named_status_fails_only_after_the_whole_wait():
    page = Shown((0, "pending"))
    assert not page.judge().passed
    assert (page.now >= 5, page.reloads) == (True, 1)


def test_another_status_is_not_the_named_failure():
    with pytest.raises(ValueError):
        Shown((0, "confirmed")).judge()


def example(steps) -> Journey:
    return Journey("example", {"device": ("desktop",)}, steps, frozenset({("order_created", None)}))


def concluding(passed):
    def steps(page, values, progress):
        assert progress.asks("order_created")
        assert not progress.asks("element_enabled", "Place order")
        progress.conclude(Verdict(passed, "no order was made"))
        raise AssertionError("the run should have stopped")

    return example(steps)


@pytest.mark.parametrize(
    ("passed", "result", "reason"), [(True, "pass", None), (False, "fail", "no order was made")]
)
def test_the_run_stops_at_the_verdict(passed, result, reason):
    run = run_journey(concluding(passed), FakeEnvironment(), FakeBrowser(), assertion=CREATED)
    assert (run.result, run.reason) == (result, reason)


def test_a_verdict_without_the_run_lock_is_an_error():
    environment = FakeEnvironment(check_error=RunLockLost("the run lock was lost"))
    run = run_journey(concluding(False), environment, FakeBrowser(), assertion=CREATED)
    assert (run.result, run.reason) == ("error", "the run lock was lost")


def test_an_assertion_that_is_never_reached_is_an_error():
    journey = example(lambda page, values, progress: None)
    run = run_journey(journey, FakeEnvironment(), FakeBrowser(), assertion=CREATED)
    assert run.result == "error"
    assert "never checked" in run.reason


def test_a_journey_that_breaks_is_an_error_not_a_failure():
    def steps(page, values, progress):
        raise JourneyFailed("the page was not what was expected")

    run = run_journey(example(steps), FakeEnvironment(), FakeBrowser(), assertion=CREATED)
    assert run.result == "error"


def test_an_assertion_the_journey_cannot_check_is_refused_before_the_reset():
    environment = FakeEnvironment()
    with pytest.raises(ValueError):
        run_journey(example(None), environment, FakeBrowser(), assertion=ENABLED)
    assert environment.resets == []


def test_the_scenario_goes_to_the_reset_and_not_into_the_result():
    environment = FakeEnvironment()
    scenario = Scenario(flags=frozenset({"B005"}))
    run = run_journey(
        concluding(True), environment, FakeBrowser(), assertion=CREATED, scenario=scenario
    )
    assert (run.result, environment.scenarios) == ("pass", [scenario])
    assert "B005" not in json.dumps(asdict(run))


def test_the_prices_and_coupons_match_the_seed():
    assert {p[0]: p[4] for p in seed.PRODUCTS} == fixtures.PRICES
    assert {c[0]: c[1:] for c in seed.COUPONS} == fixtures.COUPONS


@pytest.mark.parametrize(
    ("product", "quantity"), [("p_mug", 1), ("p_mug", 3), ("p_pen", 12), ("p_mug", 12)]
)
@pytest.mark.parametrize("code", ["", "WELCOME10", "welcome10", "FLAT200"])
def test_the_right_amounts_are_what_a_correct_shop_charges(product, quantity, code):
    shop = TestClient(api_app)
    sign_in(shop, "asha@shoplab.test")
    shop.put(f"/cart/items/{product}", json={"quantity": quantity})
    cart = shop.get("/cart", params={"coupon": code}).json()
    if "total" not in cart:  # the coupon needs a bigger cart
        cart = shop.get("/cart").json()

    assert fixtures.amounts(product, quantity, code) == (cart["total"], cart["subtotal"])


def test_no_flag_is_named_in_rootproofs_code():
    flags = {flag["id"] for flag in flags_client.get("/flags").json()}
    for path in (ROOT / "rootproof").rglob("*.py"):
        assert not set(re.findall(r"\bB\d{3}\b", path.read_text())) & flags, path


def test_the_command_takes_an_assertion(monkeypatch, capsys):
    seen = []

    def fake(journey, environment, browser, params, assertion=None, **options):
        seen.append(assertion)
        return Result(journey.name, params, result="fail", reason="it showed pending")

    monkeypatch.setattr(cli, "run_journey", fake)
    given = {"check": "order_status", "expect": "confirmed", "fails_when": "pending"}
    assert cli.main(["journey", "checkout", "--assert", json.dumps(given)]) == 1
    assert seen == [Assertion.parse(given)]
    assert "fail " in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["checkout", "--assert", "not json"],
        ["checkout", "--assert", '{"check": "page_text"}'],
        ["search", "--assert", '{"check": "order_created"}'],
    ],
)
def test_the_command_refuses_an_assertion_it_cannot_check(args, capsys):
    assert cli.main(["journey", *args]) == 2
    assert capsys.readouterr().err.startswith("rootproof: ")


@pytest.mark.parametrize(
    "within_s", [0.001, 29.9, 120.1, 1e9, float("inf"), float("nan"), True, "60", None]
)
def test_a_wait_outside_30_to_120_seconds_is_refused(within_s):
    given = {"check": "order_status", "expect": "confirmed", "fails_when": "pending"}
    with pytest.raises(ValueError):
        Assertion.parse(given | {"within_s": within_s})


@pytest.mark.parametrize("within_s", [30, 60.5, 120])
def test_a_wait_from_30_to_120_seconds_is_taken(within_s):
    given = {"check": "order_status", "expect": "confirmed", "fails_when": "pending"}
    assert Assertion.parse(given | {"within_s": within_s}).within_s == within_s
