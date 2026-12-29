"""Checkout, payment outcomes and the orders worker."""

import pytest
from conftest import run_worker, sign_in
from shoplab.common import db
from shoplab.payments import main as payments
from shoplab.worker.jobs import confirm_order

CHECKOUT = {"shipping_name": "Asha Rao", "shipping_address": "12 Lake Road, Pune"}


def stock(product_id: str) -> int:
    with db.transaction() as conn:
        row = conn.execute("SELECT stock FROM products WHERE id = %s", (product_id,)).fetchone()
        return row["stock"]


def order(client, **extra):
    client.put("/cart/items/p_mug", json={"quantity": 2})
    return client.post("/orders", json=CHECKOUT | extra)


def test_order_goes_from_pending_to_confirmed(asha):
    placed = order(asha, coupon="welcome10")
    assert placed.status_code == 201
    body = placed.json()
    assert (body["status"], body["payment_status"], body["total"]) == ("pending", "paid", 80820)
    assert asha.get("/cart").json()["items"] == []

    before = stock("p_mug")
    run_worker()
    assert asha.get(f"/orders/{body['id']}").json()["status"] == "confirmed"
    assert stock("p_mug") == before - 2


def test_confirming_twice_takes_stock_once(asha):
    order_id = order(asha).json()["id"]
    run_worker()
    after = stock("p_mug")
    confirm_order(order_id, carrier={})
    assert stock("p_mug") == after


@pytest.mark.parametrize(
    ("mode", "status_code"), [("decline", 402), ("error", 502), ("timeout", 502)]
)
def test_failed_payment_closes_the_order_and_keeps_the_cart(asha, mode, status_code):
    payments.set_config(payments.Config(mode=mode))
    assert order(asha).status_code == status_code

    [failed] = asha.get("/orders").json()
    assert (failed["status"], failed["payment_status"]) == ("payment_failed", "failed")
    assert asha.get("/cart").json()["items"][0]["quantity"] == 2
    # Nothing is left for the provider to charge later.
    assert payments.charges[failed["id"]].status in ("declined", "voided")


def test_charge_that_finishes_after_a_timeout_stays_voided(asha):
    payments.set_config(payments.Config(mode="timeout"))
    order(asha)
    order_id = asha.get("/orders").json()[0]["id"]
    payments.set_config(payments.Config())
    late = payments.create_charge(payments.ChargeRequest(order_id=order_id, amount=1))
    assert late.status == "voided"


def test_out_of_stock_after_payment_is_cancelled_and_refunded(asha):
    order_id = order(asha).json()["id"]
    with db.transaction() as conn:
        conn.execute("UPDATE products SET stock = 1 WHERE id = 'p_mug'")
    run_worker()
    result = asha.get(f"/orders/{order_id}").json()
    assert (result["status"], result["payment_status"]) == ("cancelled", "refunded")
    assert stock("p_mug") == 1
    assert payments.charges[order_id].status == "refunded"


def test_empty_cart_cannot_be_ordered(asha):
    assert asha.post("/orders", json=CHECKOUT).status_code == 409


def test_name_with_an_apostrophe(asha):
    placed = order(asha, shipping_name="Nora O'Brien")
    assert placed.json()["shipping_name"] == "Nora O'Brien"


def test_another_customers_order_is_not_found(api, asha):
    order_id = order(asha).json()["id"]
    sign_in(api, "ben@shoplab.test")
    assert api.get(f"/orders/{order_id}").status_code == 404
    assert api.get("/orders").json() == []
