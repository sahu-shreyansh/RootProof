"""Checkout and order history."""

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from shoplab.api.auth import CurrentUser
from shoplab.api.cart import price_cart
from shoplab.common import db, flags, payments_client, telemetry
from shoplab.common.queue import enqueue_confirmation

log = logging.getLogger("shoplab.orders")

router = APIRouter()


class Checkout(BaseModel):
    shipping_name: str = Field(min_length=1, max_length=100)
    shipping_address: str = Field(min_length=5, max_length=500)
    coupon: str | None = Field(default=None, max_length=40)


class OrderLine(BaseModel):
    product_id: str
    name: str
    unit_price: int
    quantity: int


class OrderSummary(BaseModel):
    id: str
    status: str
    payment_status: str
    total: int
    created_at: datetime


class Order(OrderSummary):
    shipping_name: str
    shipping_address: str
    coupon_code: str | None
    subtotal: int
    discount: int
    items: list[OrderLine]


def _load(order_id: str, user_id: str) -> Order:
    with db.transaction() as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE id = %s AND user_id = %s", (order_id, user_id)
        ).fetchone()
        if not order:
            raise HTTPException(404, "We couldn't find that order.")
        items = conn.execute(
            """SELECT product_id, name, unit_price, quantity FROM order_items
               WHERE order_id = %s ORDER BY name""",
            (order_id,),
        ).fetchall()
    return Order(**order, items=items)


def _place(user_id: str, body: Checkout) -> tuple[str, int]:
    """Turn the cart into a pending order, in one transaction."""
    order_id = f"o_{uuid.uuid4().hex[:12]}"
    with db.transaction() as conn:
        cart = price_cart(conn, user_id, body.coupon)
        if not cart.items:
            raise HTTPException(409, "Your cart is empty.")
        if flags.is_on("B005"):
            name = body.shipping_name.replace("%", "%%")
            conn.execute(
                f"""INSERT INTO orders (id, user_id, shipping_name, shipping_address, coupon_code,
                                       subtotal, discount, total)
                   VALUES (%s, %s, '{name}', %s, %s, %s, %s, %s)""",  # noqa: S608
                (
                    order_id,
                    user_id,
                    body.shipping_address,
                    cart.coupon_code,
                    cart.subtotal,
                    cart.discount,
                    cart.total,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO orders (id, user_id, shipping_name, shipping_address, coupon_code,
                                       subtotal, discount, total)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    order_id,
                    user_id,
                    body.shipping_name,
                    body.shipping_address,
                    cart.coupon_code,
                    cart.subtotal,
                    cart.discount,
                    cart.total,
                ),
            )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO order_items VALUES (%s, %s, %s, %s, %s)",
                [(order_id, i.product_id, i.name, i.unit_price, i.quantity) for i in cart.items],
            )
        conn.execute("DELETE FROM cart_items WHERE user_id = %s", (user_id,))
    return order_id, cart.total


def _mark_failed(order_id: str, user_id: str) -> None:
    """Close the unpaid order and put its items back in the cart."""
    with db.transaction() as conn:
        conn.execute(
            """UPDATE orders SET status = 'payment_failed', payment_status = 'failed',
               updated_at = now() WHERE id = %s""",
            (order_id,),
        )
        conn.execute(
            """INSERT INTO cart_items
               SELECT %s, product_id, quantity FROM order_items WHERE order_id = %s
               ON CONFLICT (user_id, product_id) DO UPDATE
               SET quantity = least(cart_items.quantity + EXCLUDED.quantity, 99)""",
            (user_id, order_id),
        )


@router.post("/orders", status_code=201)
def checkout(body: Checkout, user: CurrentUser) -> Order:
    order_id, total = _place(user.id, body)
    telemetry.annotate(order_id=order_id)
    ids = {"order_id": order_id, "user_id": user.id}
    log.info("order placed", extra=ids)

    if flags.is_on("B001"):
        outcome = payments_client.charge(order_id, total)
        if outcome == "declined":
            _mark_failed(order_id, user.id)
            log.warning("order payment %s", outcome, extra=ids)
            raise HTTPException(402, "Your payment was declined. You haven't been charged.")
        if outcome == "unavailable":
            return _load(order_id, user.id)
    else:
        outcome = payments_client.charge(order_id, total)
        if outcome != "paid":
            _mark_failed(order_id, user.id)
            log.warning("order payment %s", outcome, extra=ids)
            raise HTTPException(
                402 if outcome == "declined" else 502,
                "Your payment was declined. You haven't been charged."
                if outcome == "declined"
                else "We couldn't reach the payment provider. "
                "Your cart is saved, so please try again.",
            )

    with db.transaction() as conn:
        conn.execute(
            "UPDATE orders SET payment_status = 'paid', updated_at = now() WHERE id = %s",
            (order_id,),
        )
    enqueue_confirmation(order_id)
    return _load(order_id, user.id)


@router.get("/orders")
def list_orders(user: CurrentUser) -> list[OrderSummary]:
    with db.transaction() as conn:
        rows = conn.execute(
            """SELECT id, status, payment_status, total, created_at FROM orders
               WHERE user_id = %s ORDER BY created_at DESC LIMIT 100""",
            (user.id,),
        ).fetchall()
    return [OrderSummary(**row) for row in rows]


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: CurrentUser) -> Order:
    order = _load(order_id, user.id)
    telemetry.annotate(order_id=order_id)
    return order
