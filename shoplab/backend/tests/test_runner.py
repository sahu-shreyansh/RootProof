"""The journey runner, its fixtures and the Playwright version. No browser is needed here."""

import json
import re
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

import pytest
from shoplab.common import seed

from rootproof.apps import cli
from rootproof.connectors import docker_sandbox
from rootproof.connectors.browser import BrowserFailure, SeenRequest
from rootproof.connectors.test_environment import EnvironmentFailure, ResetDone, RunLockLost
from rootproof.core.reproduce.runner import Journey, JourneyFailed, Result, run_journey
from rootproof.journeys.shoplab import JOURNEYS, fixtures

ROOT = Path(__file__).parents[3]


class FakeEnvironment:
    def __init__(self, reset_error=None, check_error=None):
        self.resets = []
        self.scenarios = []
        self.reset_error = reset_error
        self.check_error = check_error

    @contextmanager
    def run(self, wait_s=180):
        yield self

    def reset(self, scenario=None, payment="succeed"):
        if self.reset_error:
            raise self.reset_error
        self.resets.append(payment)
        self.scenarios.append(scenario)
        return ResetDone(environment="staging", app_version="9.9")

    def check(self):
        if self.check_error:
            raise self.check_error


class FakeBrowser:
    def __init__(self, error=None):
        self.devices = []
        self.error = error
        self.requests = [
            SeenRequest("r1", "GET", "/api/cart", 200),
            SeenRequest("r2", "POST", "/api/orders", 201),
        ]

    @contextmanager
    def session(self, device):
        if self.error:
            raise self.error
        self.devices.append(device)
        yield self

    page = None


def journey(steps=lambda page, values, progress: None) -> Journey:
    allowed = {"device": ("desktop", "mobile"), "payment": ("succeed", "decline")}
    return Journey("example", allowed, steps)


def test_a_finished_journey_passes_and_reports_what_it_did():
    def steps(page, values, progress):
        progress.order_id = "o_1"
        progress.order_request_id = "r2"

    environment, browser = FakeEnvironment(), FakeBrowser()
    result = run_journey(journey(steps), environment, browser, {"payment": "decline"})

    assert (result.result, result.reason) == ("pass", None)
    assert result.params == {"device": "desktop", "payment": "decline"}
    assert environment.resets == ["decline"]
    assert browser.devices == ["desktop"]
    assert (result.order_id, result.environment, result.app_version) == ("o_1", "staging", "9.9")
    assert [(r["request_id"], r["submitted_order"]) for r in result.requests] == [
        ("r1", False),
        ("r2", True),
    ]
    json.dumps(asdict(result))


@pytest.mark.parametrize("params", [{"payment": "free"}, {"colour": "red"}])
def test_only_listed_values_are_taken(params):
    environment = FakeEnvironment()
    with pytest.raises(ValueError):
        run_journey(journey(), environment, FakeBrowser(), params)
    assert environment.resets == []


def test_losing_the_run_lock_makes_the_result_an_error():
    environment = FakeEnvironment(check_error=RunLockLost("the run lock was lost"))
    result = run_journey(journey(), environment, FakeBrowser())
    assert (result.result, result.reason) == ("error", "the run lock was lost")


def test_a_failed_reset_is_an_error_and_nothing_runs():
    ran = []
    environment = FakeEnvironment(reset_error=EnvironmentFailure("reset failed"))
    result = run_journey(journey(lambda *a: ran.append(1)), environment, FakeBrowser())
    assert (result.result, result.reason, ran) == ("error", "reset failed", [])


def test_a_browser_that_cannot_be_reached_is_an_error():
    browser = FakeBrowser(error=BrowserFailure("can't reach the browser server"))
    result = run_journey(journey(), FakeEnvironment(), browser)
    assert (result.result, result.reason) == ("error", "can't reach the browser server")


def test_an_unexpected_exception_names_the_step_but_not_its_text():
    def steps(page, values, progress):
        progress.step("fill in the form")
        raise RuntimeError("the page said: Asha Rao")

    result = run_journey(journey(steps), FakeEnvironment(), FakeBrowser())
    assert (result.result, result.reason) == ("error", "fill in the form: RuntimeError")


def test_a_journey_can_say_what_went_wrong():
    def steps(page, values, progress):
        progress.step("place the order")
        raise JourneyFailed("the shop refused the order (HTTP 500)")

    result = run_journey(journey(steps), FakeEnvironment(), FakeBrowser())
    assert result.reason == "place the order: the shop refused the order (HTTP 500)"


def test_there_are_five_journeys():
    assert set(JOURNEYS) == {"sign_up", "search", "add_to_cart", "checkout", "order_history"}


def test_the_fixtures_match_the_seed_data():
    assert {id: (email, name) for id, email, name in seed.USERS} == fixtures.ACCOUNTS
    assert {p[0]: p[1] for p in seed.PRODUCTS} == fixtures.PRODUCTS
    assert fixtures.PASSWORD == seed.SEED_PASSWORD


def test_the_playwright_versions_match():
    package = json.loads((ROOT / "shoplab/frontend/package.json").read_text())
    makefile = (ROOT / "Makefile").read_text()
    project = (ROOT / "pyproject.toml").read_text()
    image = (ROOT / "infra/browser.Dockerfile").read_text()
    found = {
        "package.json": package["devDependencies"]["@playwright/test"],
        "Makefile": re.search(r"^PLAYWRIGHT_VERSION = (\S+)$", makefile, re.M)[1],
        "pyproject.toml": re.search(r'"playwright==([\d.]+)"', project)[1],
        "browser.Dockerfile image": re.search(r"playwright:v([\d.]+)-", image)[1],
        "browser.Dockerfile package": re.search(r" playwright@([\d.]+)", image)[1],
        "docker_sandbox.py": docker_sandbox.IMAGE.split(":")[1],
    }
    assert len(set(found.values())) == 1, found


@pytest.mark.parametrize(("outcome", "code"), [("pass", 0), ("error", 1)])
def test_the_command_runs_every_journey_on_both_devices(monkeypatch, capsys, outcome, code):
    ran = []

    def fake(journey, environment, browser, params, **options):
        ran.append((journey.name, params["device"]))
        return Result(journey.name, params, result=outcome)

    monkeypatch.setattr(cli, "run_journey", fake)
    assert cli.main(["journey", "all", "--device", "both"]) == code
    assert len(ran) == len(set(ran)) == 10
    assert capsys.readouterr().out.count(outcome) == 10


def test_the_command_refuses_a_value_a_journey_does_not_take(capsys):
    assert cli.main(["journey", "search", "--payment", "decline"]) == 2
    assert "payment" in capsys.readouterr().err
