"""The journeys on the running stack, with every flag off. Run by `make journeys`.

Each run resets the shop, so everything in its data is lost.
"""

from contextlib import contextmanager

import pytest

from rootproof.connectors.playwright_browser import PlaywrightBrowser
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.core.reproduce.runner import run_journey
from rootproof.journeys.shoplab import JOURNEYS

# Holds the shop's answer to a coupon back, as a slow shop would.
SLOW_COUPON = """
const real = window.fetch;
window.fetch = async (url, init) => {
  if (String(url).includes("coupon=")) await new Promise((done) => setTimeout(done, 3000));
  return real(url, init);
};
"""


class SlowCouponBrowser(PlaywrightBrowser):
    @contextmanager
    def session(self, device):
        with super().session(device) as session:
            session.page.add_init_script(SLOW_COUPON)
            yield session


@pytest.fixture(scope="module", autouse=True)
def leave_the_shop_as_it_started():
    yield
    with ShopLabEnvironment().run() as turn:
        turn.reset()


def run(name, browser=None, **params):
    browser = browser or PlaywrightBrowser()
    result = run_journey(JOURNEYS[name], ShopLabEnvironment(), browser, params)
    assert (result.result, result.reason) == ("pass", None)
    return result


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize("name", list(JOURNEYS))
def test_every_journey_passes(name, device):
    result = run(name, device=device)

    assert result.requests and all(r["request_id"] for r in result.requests)
    assert (result.environment, bool(result.app_version)) == ("staging", True)


def test_an_order_reports_its_id_and_the_request_that_made_it():
    result = run("checkout", quantity=2)

    [submit] = [r for r in result.requests if r["submitted_order"]]
    assert (submit["method"], submit["path"], submit["status"]) == ("POST", "/api/orders", 201)
    assert result.order_id.startswith("o_")
    assert result.readings["checkout_total"] == 89800


@pytest.mark.parametrize("payment", ["decline", "error", "timeout"])
def test_a_payment_that_does_not_go_through(payment):
    result = run("order_history", payment=payment)

    [submit] = [r for r in result.requests if r["submitted_order"]]
    assert submit["status"] in (402, 502)
    assert result.order_id.startswith("o_")


@pytest.mark.parametrize("code", ["WELCOME10", "welcome10"])
def test_a_coupon_in_either_spelling(code):
    assert run("checkout", coupon=code).readings["checkout_total"] == 40410


def test_a_coupon_the_shop_refuses_leaves_the_total_as_it_was():
    assert run("checkout", coupon="FLAT200").readings["checkout_total"] == 44900


def test_the_total_is_read_after_a_slow_coupon_answer():
    result = run("checkout", browser=SlowCouponBrowser(), coupon="WELCOME10")
    assert result.readings["checkout_total"] == 40410


def test_a_large_quantity_and_another_account():
    result = run("add_to_cart", account="u_nora", product="p_pen", quantity=12)
    assert result.readings["cart_total"] > 0
