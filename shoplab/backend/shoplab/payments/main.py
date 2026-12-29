"""Mock payment provider. No real payment is ever made.

The starting behaviour comes from PAYMENTS_MODE and PAYMENTS_DELAY_MS. ``PUT /config``
changes it while running. Charges are kept in memory and keyed by order, so repeating a
charge for the same order returns the first result.
"""

import logging
import os
import threading
import time
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from shoplab.common import telemetry

log = logging.getLogger("shoplab.payments")

Mode = Literal["succeed", "decline", "error", "timeout"]


class Config(BaseModel):
    mode: Mode = "succeed"
    delay_ms: int = Field(default=0, ge=0, le=60_000)
    # In timeout mode, how long to hold the request. Must exceed the shop's own timeout.
    hang_ms: int = Field(default=15_000, ge=0, le=60_000)


class ChargeRequest(BaseModel):
    order_id: str
    amount: int = Field(ge=0)


class Charge(BaseModel):
    order_id: str
    amount: int
    status: Literal["succeeded", "declined", "voided", "refunded"]


def config_from_env() -> Config:
    return Config(
        mode=os.environ.get("PAYMENTS_MODE") or "succeed",
        delay_ms=int(os.environ.get("PAYMENTS_DELAY_MS") or 0),
    )


telemetry.setup("shoplab-payments")
app = FastAPI(title="ShopLab mock payments")
# /config is how a test sets the provider up, which no investigator should see.
telemetry.instrument_app(app, quiet="/config")

config = config_from_env()
charges: dict[str, Charge] = {}
lock = threading.Lock()


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/config")
def get_config() -> Config:
    return config


@app.put("/config")
def set_config(new: Config) -> Config:
    global config
    config = new
    return config


@app.post("/config/reset")
def reset_config() -> Config:
    return set_config(config_from_env())


@app.get("/config/charges")
def list_charges() -> list[Charge]:
    return list(charges.values())


@app.delete("/config/charges", status_code=204)
def clear_charges() -> None:
    with lock:
        charges.clear()


@app.post("/charges")
def create_charge(request: ChargeRequest) -> Charge:
    telemetry.annotate(order_id=request.order_id)
    current = config
    time.sleep((current.hang_ms if current.mode == "timeout" else current.delay_ms) / 1000)
    if current.mode == "error":
        log.error("provider error", extra={"order_id": request.order_id})
        raise HTTPException(503, "Payment provider unavailable")
    status = "declined" if current.mode == "decline" else "succeeded"
    with lock:
        # setdefault: a charge voided while we were waiting stays voided.
        charge = charges.setdefault(
            request.order_id,
            Charge(order_id=request.order_id, amount=request.amount, status=status),
        )
    log.info("charge %s", charge.status, extra={"order_id": charge.order_id})
    return charge


@app.post("/charges/{order_id}/cancel")
def cancel_charge(order_id: str) -> Charge:
    """Void a charge, or refund it if it already went through. Safe to repeat."""
    telemetry.annotate(order_id=order_id)
    with lock:
        charge = charges.get(order_id)
        if charge is None:
            charge = Charge(order_id=order_id, amount=0, status="voided")
        elif charge.status == "succeeded":
            charge = charge.model_copy(update={"status": "refunded"})
        charges[order_id] = charge
    log.info("charge %s", charge.status, extra={"order_id": order_id})
    return charge
