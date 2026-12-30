"""ShopLab's five journeys, written as a customer would do them.

Each one finishes where the shop behaves as it should, and raises otherwise.
"""

import re
from decimal import Decimal
from urllib.parse import urlsplit

from playwright.sync_api import Expect, Page

from rootproof.core.reproduce.runner import Journey, JourneyFailed, Progress
from rootproof.journeys.shoplab import fixtures

# Its own, so that the wait doesn't change for anything else using Playwright.
expect = Expect()
expect.set_options(timeout=15_000)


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
    expect(page.get_by_role("heading", name="Checkout")).to_be_visible()
    if values.get("coupon"):
        _apply_coupon(page, values["coupon"], progress)
    summary = page.get_by_role("region", name="Order summary")
    total = summary.locator("dl div").filter(has=page.get_by_text("Total", exact=True))
    progress.readings["checkout_total"] = _paise(total.locator("dd").inner_text())

    progress.step("place the order")
    page.get_by_label("Full name").fill(fixtures.ACCOUNTS[values["account"]][1])
    page.get_by_label("Address").fill(fixtures.ADDRESS)

    def submit(response) -> bool:
        return response.request.method == "POST" and urlsplit(response.url).path == "/api/orders"

    with page.expect_response(submit) as answer:
        page.get_by_role("button", name="Place order").click()
    response = answer.value
    progress.order_request_id = response.headers.get("x-request-id")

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
ORDER = ITEM | {
    "coupon": ("", "WELCOME10", "welcome10", "FLAT200"),
    "payment": ("succeed", "decline", "error", "timeout"),
}

JOURNEYS = {
    journey.name: journey
    for journey in (
        Journey("sign_up", ACCOUNT | DEVICE, sign_up),
        Journey("search", DEVICE | PRODUCT, search),
        Journey("add_to_cart", ITEM, add_to_cart),
        Journey("checkout", ORDER, checkout),
        Journey("order_history", ORDER, order_history),
    )
}
