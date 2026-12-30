"""ShopLab's five journeys, written as a customer would do them.

Each one finishes where the shop behaves as it should, and raises otherwise.
"""

import re
from decimal import Decimal
from urllib.parse import urlsplit

from playwright.sync_api import Expect, Page, TimeoutError

from rootproof.core.reproduce.assertions import (
    judge_amount,
    judge_created,
    judge_enabled,
    judge_status,
)
from rootproof.core.reproduce.runner import Journey, JourneyFailed, Progress
from rootproof.journeys.shoplab import fixtures

# Its own, so that the wait doesn't change for anything else using Playwright.
expect = Expect()
expect.set_options(timeout=15_000)

STATUS_LABELS = {
    "Pending": "pending",
    "Confirmed": "confirmed",
    "Payment failed": "payment_failed",
    "Cancelled": "cancelled",
}


def _paise(text: str) -> int:
    return int(Decimal(text.replace("₹", "").replace(",", "").strip()) * 100)


def _sign_in(page: Page, account: str, progress: Progress) -> None:
    progress.step("sign in")
    email, name = fixtures.ACCOUNTS[account]
    page.goto("/sign-in")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill(fixtures.PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("navigation", name="Account")).to_contain_text(name)


def _find(page: Page, product: str, progress: Progress) -> None:
    """Search for the product and open its page."""
    progress.step("search")
    name = fixtures.PRODUCTS[product]
    page.goto("/")
    page.get_by_label("Search products").fill(name)
    page.get_by_role("button", name="Search").click()
    expect(page.get_by_role("heading", name=f"Results for “{name}”")).to_be_visible()
    cards = page.get_by_role("main").get_by_role("link")
    cards.filter(has=page.get_by_text(name, exact=True)).click()
    expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()


def _check_amount(progress: Progress, name: str, right: int, undiscounted: int) -> None:
    if progress.asks("amount_equals", name):
        shown = progress.readings[name]
        progress.conclude(judge_amount(progress.assertion, shown, right, undiscounted))


def _is_order(request) -> bool:
    return request.method == "POST" and urlsplit(request.url).path == "/api/orders"


def _submit(page: Page):
    """Press Place order. Returns the answer, or None if the request got none."""
    sent = []

    def note(request) -> None:
        if _is_order(request):
            sent.append(request)

    page.on("request", note)
    try:
        with page.expect_response(lambda r: _is_order(r.request), timeout=45_000) as answer:
            page.get_by_role("button", name="Place order").click()
        return answer.value
    except TimeoutError:
        if not sent:
            raise  # the script broke before anything was submitted
        return None
    finally:
        page.remove_listener("request", note)


def _orders(page: Page):
    """The rows of the order history, once it has loaded."""
    page.goto("/orders")
    loaded = re.compile("^(Your orders|No orders yet)$")
    expect(page.get_by_role("heading", name=loaded)).to_be_visible()
    return page.get_by_role("main").get_by_role("listitem")


def _order_status(page: Page) -> str:
    label = page.get_by_role("main").get_by_role("status").locator("strong")
    expect(label).to_be_visible()
    return STATUS_LABELS[label.inner_text().split(",")[0]]


def _check_order(page: Page, response, progress: Progress) -> None:
    """The assertions about what submitting the order did."""
    status = response.status if response else None
    answer = f"the shop answered HTTP {status}" if status else "the shop gave no answer"
    if progress.asks("order_created"):
        if status in (401, 409):  # signed out, or an empty cart: the script's fault
            raise JourneyFailed(answer)
        progress.conclude(judge_created(progress.assertion, _orders(page).count(), answer))
    if progress.asks("order_status"):
        if status == 201:
            progress.order_id = response.json()["id"]
        else:
            rows = _orders(page)
            if not rows.count():
                raise JourneyFailed(f"{answer} and there is no order to look at")
            progress.order_id = rows.first.get_by_role("link").inner_text()
        page.goto(f"/orders/{progress.order_id}")
        progress.conclude(
            judge_status(
                progress.assertion,
                read=lambda: _order_status(page),
                pause=lambda seconds: (progress.halt(), page.wait_for_timeout(seconds * 1000)),
                reload=page.reload,
            )
        )


def _fill_cart(page: Page, values, progress: Progress) -> None:
    _sign_in(page, values["account"], progress)
    _find(page, values["product"], progress)
    progress.step("add to cart")
    page.get_by_label("Quantity").fill(str(values["quantity"]))
    page.get_by_role("button", name="Add to cart").click()
    page.get_by_role("link", name="View cart").click()
    expect(page.get_by_role("heading", name="Your cart")).to_be_visible()
    name = fixtures.PRODUCTS[values["product"]]
    expect(page.get_by_label(f"Quantity of {name}")).to_have_value(str(values["quantity"]))
    total = page.get_by_role("main").locator("p", has_text=re.compile("^Total")).locator("strong")
    progress.readings["cart_total"] = _paise(total.inner_text())
    _, subtotal = fixtures.amounts(values["product"], values["quantity"])
    _check_amount(progress, "cart_total", subtotal, subtotal)


def _apply_coupon(page: Page, code: str, progress: Progress) -> None:
    progress.step("apply the coupon")
    apply = page.get_by_role("button", name="Apply")
    page.get_by_label("Coupon").fill(code)
    with page.expect_response(lambda r: "/api/cart?coupon=" in r.url):
        apply.click()
    # The button is enabled again once the page shows the answer.
    expect(apply).to_be_enabled()


def _order(page: Page, values, progress: Progress) -> None:
    """Fill the cart, check out, and see the order through to how it should end."""
    _fill_cart(page, values, progress)
    progress.step("check out")
    page.get_by_role("link", name="Checkout", exact=True).click()
    expect(page.get_by_role("heading", name="Checkout")).to_be_visible()  # its data is loaded
    if progress.asks("element_enabled", "Place order"):
        button = page.get_by_role("button", name="Place order")
        if not button.count():
            raise JourneyFailed("there is no Place order button")
        progress.conclude(judge_enabled(progress.assertion, button.is_enabled()))
    if values.get("coupon"):
        _apply_coupon(page, values["coupon"], progress)
    summary = page.get_by_role("region", name="Order summary")
    total = summary.locator("dl div").filter(has=page.get_by_text("Total", exact=True))
    progress.readings["checkout_total"] = _paise(total.locator("dd").inner_text())
    item = values["product"], values["quantity"], values["coupon"]
    _check_amount(progress, "checkout_total", *fixtures.amounts(*item))

    progress.step("place the order")
    page.get_by_label("Full name").fill(fixtures.ACCOUNTS[values["account"]][1])
    page.get_by_label("Address").fill(fixtures.ADDRESS)

    response = _submit(page)
    if response:
        progress.order_request_id = response.headers.get("x-request-id")
    _check_order(page, response, progress)
    if not response:
        raise JourneyFailed("the shop gave no answer to the order")

    progress.step("see how the order ended")
    paying = values.get("payment", "succeed") == "succeed"
    if paying != (response.status == 201):
        raise JourneyFailed(f"the shop answered the order with HTTP {response.status}")
    if paying:
        expect(page).to_have_url(re.compile(r"/orders/o_\w+$"))
        progress.order_id = page.url.rsplit("/", 1)[-1]
        expect(page.get_by_text("Thank you. Your order is confirmed.")).to_be_visible(
            timeout=30_000
        )
    else:
        expect(page.get_by_role("main").get_by_role("alert")).to_be_visible()
        page.get_by_role("link", name="Orders", exact=True).click()
        newest = page.get_by_role("main").get_by_role("listitem").first
        expect(newest).to_contain_text("Payment failed")
        progress.order_id = newest.get_by_role("link").inner_text()


def sign_up(page: Page, values, progress: Progress) -> None:
    progress.step("sign up")
    name = fixtures.ACCOUNTS[values["account"]][1]
    page.goto("/sign-up")
    page.get_by_label("Name").fill(name)
    page.get_by_label("Email").fill(fixtures.NEW_EMAIL)
    page.get_by_label("Password").fill(fixtures.PASSWORD)
    page.get_by_role("button", name="Create account").click()
    header = page.get_by_role("navigation", name="Account")
    expect(header).to_contain_text(name)
    expect(header).to_contain_text("Cart (0)")


def search(page: Page, values, progress: Progress) -> None:
    _find(page, values["product"], progress)


def add_to_cart(page: Page, values, progress: Progress) -> None:
    _fill_cart(page, values, progress)


def checkout(page: Page, values, progress: Progress) -> None:
    _order(page, values, progress)


def order_history(page: Page, values, progress: Progress) -> None:
    _order(page, values, progress)  # the seed data has no orders
    progress.step("look at the order history")
    page.goto("/orders")
    row = page.get_by_role("main").get_by_role("listitem").filter(has_text=progress.order_id)
    paid = values["payment"] == "succeed"
    expect(row).to_contain_text("Confirmed" if paid else "Payment failed")


DEVICE = {"device": ("desktop", "mobile")}
ACCOUNT = {"account": tuple(fixtures.ACCOUNTS)}
PRODUCT = {"product": ("p_mug", *[p for p in fixtures.PRODUCTS if p != "p_mug"])}
ITEM = ACCOUNT | DEVICE | PRODUCT | {"quantity": range(1, 100)}
CART_CHECKS = frozenset({("amount_equals", "cart_total")})
ORDER_CHECKS = CART_CHECKS | {
    ("amount_equals", "checkout_total"),
    ("element_enabled", "Place order"),
    ("order_created", None),
    ("order_status", None),
}
ORDER = ITEM | {
    "coupon": ("", "WELCOME10", "welcome10", "FLAT200"),
    "payment": ("succeed", "decline", "error", "timeout"),
}

# How an order should end, by how the payment goes.
REACHES = {
    "succeed": "confirmed",
    "decline": "payment_failed",
    "error": "payment_failed",
    "timeout": "payment_failed",
}

JOURNEYS = {
    journey.name: journey
    for journey in (
        Journey("sign_up", ACCOUNT | DEVICE, sign_up),
        Journey("search", DEVICE | PRODUCT, search),
        Journey("add_to_cart", ITEM, add_to_cart, CART_CHECKS),
        Journey("checkout", ORDER, checkout, ORDER_CHECKS, REACHES),
        Journey("order_history", ORDER, order_history, ORDER_CHECKS, REACHES),
    )
}
