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
