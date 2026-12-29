"""Each planted bug: what the shop does with its flag on, and with it off."""

import pytest
from conftest import flags_client, run_worker
from shoplab.payments import main as payments

CHECKOUT = {"shipping_name": "Asha Rao", "shipping_address": "12 Lake Road, Pune"}


def switch(flag_id: str, on: bool) -> None:
    assert flags_client.put(f"/flags/{flag_id}", json={"enabled": on}).status_code == 200


def put_in_cart(client, quantity: int = 1) -> None:
    assert client.put("/cart/items/p_mug", json={"quantity": quantity}).status_code == 200


@pytest.mark.parametrize("mode", ["timeout", "error"])
@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
def test_b001_payment_without_an_answer(asha, on, mode):
    switch("B001", on)
    put_in_cart(asha)
    payments.set_config(payments.Config(mode=mode))
    response = asha.post("/orders", json=CHECKOUT)
    run_worker()

    [placed] = asha.get("/orders").json()
    items = asha.get("/cart").json()["items"]
    state = (response.status_code, placed["status"], placed["payment_status"], len(items))
    assert state == ((201, "pending", "unpaid", 0) if on else (502, "payment_failed", "failed", 1))
    assert payments.charges[placed["id"]].status == "voided"


def test_b001_leaves_a_declined_payment_alone(asha):
    switch("B001", True)
    put_in_cart(asha)
    payments.set_config(payments.Config(mode="decline"))
    assert asha.post("/orders", json=CHECKOUT).status_code == 402
    assert asha.get("/orders").json()[0]["status"] == "payment_failed"
    assert asha.get("/cart").json()["items"]


@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
def test_b003_coupon_in_lowercase(asha, on):
    switch("B003", on)
    put_in_cart(asha)
    assert asha.get("/cart?coupon=WELCOME10").json()["discount"] == 4490
    typed = asha.get("/cart?coupon=welcome10")
    order = asha.post("/orders", json=CHECKOUT | {"coupon": "welcome10"})
    if on:
        assert (typed.status_code, order.status_code) == (422, 422)
    else:
        assert (typed.json()["discount"], order.json()["discount"]) == (4490, 4490)


@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
def test_b004_total_for_twelve(asha, on):
    switch("B004", on)
    put_in_cart(asha, 12)
    cart = asha.get("/cart").json()
    assert cart["items"][0]["line_total"] == 12 * 44900
    expected = (9 if on else 12) * 44900
    assert cart["total"] == expected
    placed = asha.post("/orders", json=CHECKOUT).json()
    assert (placed["total"], payments.charges[placed["id"]].amount) == (expected, expected)


def test_b004_leaves_nine_alone(asha):
    switch("B004", True)
    put_in_cart(asha, 9)
    assert asha.get("/cart").json()["total"] == 9 * 44900


# The percent signs look like query placeholders, which must not be what breaks.
NAMES = ["Nora O'Brien", "D'Arcy O'Brien", "50% Off", "Ann %s Lee"]


@pytest.mark.parametrize("name", NAMES, ids=["one-quote", "two-quotes", "percent", "percent-s"])
@pytest.mark.parametrize("on", [True, False], ids=["on", "off"])
def test_b005_names(asha, on, name):
    switch("B005", on)
    put_in_cart(asha)
    response = asha.post("/orders", json=CHECKOUT | {"shipping_name": name})
    if on and "'" in name:
        assert response.status_code == 500
        assert asha.get("/orders").json() == []
        assert asha.get("/cart").json()["items"]
    else:
        assert response.status_code == 201
        assert response.json()["shipping_name"] == name
