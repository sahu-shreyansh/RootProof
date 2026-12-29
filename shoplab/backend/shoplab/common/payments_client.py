"""The shop's side of the payment provider."""

import logging
from functools import cache
from typing import Literal

import httpx

from shoplab.common import settings

log = logging.getLogger("shoplab.payments_client")

Outcome = Literal["paid", "declined", "unavailable"]


@cache
def _client() -> httpx.Client:
    return httpx.Client(base_url=settings.PAYMENTS_URL, timeout=settings.PAYMENT_TIMEOUT_S)


def charge(order_id: str, amount: int) -> Outcome:
    try:
        response = _client().post("/charges", json={"order_id": order_id, "amount": amount})
        response.raise_for_status()
        return "paid" if response.json()["status"] == "succeeded" else "declined"
    except httpx.TimeoutException:
        log.error("payment timed out", extra={"order_id": order_id})
    except httpx.HTTPError as error:
        log.error("payment failed: %s", type(error).__name__, extra={"order_id": order_id})
    # The provider may still complete the charge, so make sure the customer isn't billed
    # for an order that we are about to mark as failed.
    cancel(order_id)
    return "unavailable"


def cancel(order_id: str) -> bool:
    try:
        _client().post(f"/charges/{order_id}/cancel").raise_for_status()
        return True
    except httpx.HTTPError as error:
        log.error("cancel failed: %s", type(error).__name__, extra={"order_id": order_id})
        return False
