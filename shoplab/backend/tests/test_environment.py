"""Rootproof's side of the reset: the run lock it keeps, and the `rootproof` command."""

import time
from contextlib import contextmanager

import pytest
from conftest import flags_client, payments_http
from shoplab.common import db
from shoplab.flags import control

from rootproof.apps import cli
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import EnvironmentFailure, RunLockBusy, RunLockLost
from rootproof.core.reproduce.runner import Journey, run_journey


@pytest.fixture(autouse=True)
def short_lock(monkeypatch):
    monkeypatch.setattr(control, "_payments", lambda: payments_http.client)
    monkeypatch.setattr(control, "LOCK_TTL_S", 1)


def environment() -> ShopLabEnvironment:
    return ShopLabEnvironment(client=flags_client, renew_every_s=0.2)


def stock() -> int:
    with db.transaction() as conn:
        return conn.execute("SELECT stock FROM products WHERE id = 'p_mug'").fetchone()["stock"]


def sell_one() -> None:
    with db.transaction() as conn:
        conn.execute("UPDATE products SET stock = 499 WHERE id = 'p_mug'")


def test_a_run_keeps_its_lock_for_longer_than_it_lasts_unrenewed():
    with environment().run() as run:
        time.sleep(2.5)
        run.check()
        assert flags_client.post("/run-lock").status_code == 409
        sell_one()
        run.reset()
        assert stock() == 500
    assert flags_client.post("/run-lock").status_code == 201


def test_a_second_run_waits_and_then_fails():
    with environment().run():
        started = time.monotonic()
        with pytest.raises(RunLockBusy), environment().run(wait_s=1.5):
            pass
        assert time.monotonic() - started >= 1.5


def test_a_run_that_loses_its_lock_says_so():
    with environment().run() as run:
        control.store().delete(control.LOCK_KEY)
        time.sleep(0.6)
        with pytest.raises(RunLockLost):
            run.check()
        with pytest.raises(RunLockLost):
            run.reset()


def test_an_unreachable_environment_is_an_environment_failure():
    nowhere = ShopLabEnvironment(url="http://127.0.0.1:1")
    with pytest.raises(EnvironmentFailure), nowhere.run(wait_s=0):
        pass


def test_the_command_resets(monkeypatch, capsys):
    monkeypatch.setattr(cli, "ShopLabEnvironment", environment)
    sell_one()
    assert cli.main(["reset"]) == 0
    assert stock() == 500
    assert cli.main(["fingerprint"]) == 0
    assert "table:products" in capsys.readouterr().out


def test_the_command_respects_a_run_that_holds_the_lock(monkeypatch, capsys):
    monkeypatch.setattr(cli, "ShopLabEnvironment", environment)
    with environment().run():
        sell_one()
        assert cli.main(["reset", "--wait", "1"]) == 1
        assert stock() == 499
    assert "another run" in capsys.readouterr().err


def test_a_check_asks_for_the_lock_at_once():
    with ShopLabEnvironment(client=flags_client, renew_every_s=60).run() as run:
        run.check()
        control.store().delete(control.LOCK_KEY)
        with pytest.raises(RunLockLost):
            run.check()


def test_a_journey_that_loses_the_lock_ends_in_error():
    class Browser:
        page = None
        requests = []

        @contextmanager
        def session(self, device):
            yield self

    def steps(page, values, progress):
        control.store().delete(control.LOCK_KEY)

    journey = Journey("example", {"device": ("desktop",)}, steps)
    environment = ShopLabEnvironment(client=flags_client, renew_every_s=60)
    result = run_journey(journey, environment, Browser())
    assert (result.result, result.reason) == ("error", "the run lock was lost")
