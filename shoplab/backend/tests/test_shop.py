"""Accounts, products, cart and coupons."""

import pytest
from conftest import sign_in

SIGN_UP = {"email": "New@Shoplab.test", "name": "Niamh O'Neill", "password": "long-enough"}


def test_sign_up_starts_a_session(api):
    created = api.post("/users", json=SIGN_UP)
    assert created.status_code == 201
    assert created.json()["email"] == "new@shoplab.test"
    assert api.get("/users/me").json() == created.json()


def test_email_can_only_be_used_once(api):
    api.post("/users", json=SIGN_UP)
    assert api.post("/users", json=SIGN_UP | {"email": "new@shoplab.TEST"}).status_code == 409


def test_wrong_password_is_rejected(api):
    body = {"email": "asha@shoplab.test", "password": "wrong-password"}
    assert api.post("/sessions", json=body).status_code == 401


def test_sign_out_ends_the_session_on_the_server(asha):
    cookies = dict(asha.cookies)
    assert asha.delete("/sessions").status_code == 204
    asha.cookies.update(cookies)
    assert asha.get("/users/me").status_code == 401


@pytest.mark.parametrize("path", ["/users/me", "/cart", "/orders", "/orders/o_1"])
def test_private_pages_need_sign_in(api, path):
    assert api.get(path).status_code == 401


def test_search_ignores_case_and_treats_wildcards_as_text(api):
    assert [p["id"] for p in api.get("/products", params={"q": "MUG"}).json()] == ["p_mug"]
    assert api.get("/products", params={"q": "%"}).json() == []


def test_product_page(api):
    assert api.get("/products/p_mug").json()["price"] == 44900
    assert api.get("/products/p_none").status_code == 404


@pytest.mark.parametrize("quantity", [1, 9, 10, 25])
def test_cart_total(asha, quantity):
    cart = asha.put("/cart/items/p_mug", json={"quantity": quantity}).json()
    assert cart["total"] == 44900 * quantity


def test_cart_rejects_more_than_the_stock(asha):
    assert asha.put("/cart/items/p_clock", json={"quantity": 6}).status_code == 409


def test_remove_from_cart(asha):
    asha.put("/cart/items/p_mug", json={"quantity": 1})
    assert asha.delete("/cart/items/p_mug").json()["items"] == []


@pytest.mark.parametrize("code", ["WELCOME10", "welcome10", " Welcome10 "])
def test_coupon_works_in_any_letter_case(asha, code):
    asha.put("/cart/items/p_mug", json={"quantity": 2})
    cart = asha.get("/cart", params={"coupon": code}).json()
    assert (cart["discount"], cart["total"]) == (8980, 80820)


@pytest.mark.parametrize("code", ["NOPE", "SUMMER25", "FLAT200"])
def test_unknown_expired_and_below_minimum_coupons_are_rejected(asha, code):
    asha.put("/cart/items/p_mug", json={"quantity": 1})
    assert asha.get("/cart", params={"coupon": code}).status_code == 422


def test_carts_are_separate(api, asha):
    asha.put("/cart/items/p_mug", json={"quantity": 1})
    sign_in(api, "ben@shoplab.test")
    assert api.get("/cart").json()["items"] == []
