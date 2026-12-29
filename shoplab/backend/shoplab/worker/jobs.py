"""Jobs run by the orders worker."""

import logging

from shoplab.common import db, payments_client, telemetry

log = logging.getLogger("shoplab.worker")


def confirm_order(order_id: str, carrier: dict[str, str]) -> None:
    """Take stock and confirm a paid order. Safe to run twice for the same order."""
    with telemetry.continue_trace("orders confirm", carrier):
        telemetry.annotate(order_id=order_id)
        if _take_stock_and_confirm(order_id):
            log.info("order confirmed", extra={"order_id": order_id})


def _take_stock_and_confirm(order_id: str) -> bool:
    with db.transaction() as conn:
        order = conn.execute(
            "SELECT status, payment_status, user_id FROM orders WHERE id = %s FOR UPDATE",
            (order_id,),
        ).fetchone()
        if not order or (order["status"], order["payment_status"]) != ("pending", "paid"):
            log.warning("order is not waiting for confirmation", extra={"order_id": order_id})
            return False
        telemetry.annotate(user_id=order["user_id"])

        # Lock products in ID order so that two orders can't deadlock.
        items = conn.execute(
            """SELECT i.product_id, i.quantity, p.stock
               FROM order_items i JOIN products p ON p.id = i.product_id
               WHERE i.order_id = %s ORDER BY p.id FOR UPDATE OF p""",
            (order_id,),
        ).fetchall()

        if any(item["stock"] < item["quantity"] for item in items):
            log.error("out of stock after payment", extra={"order_id": order_id})
            # If the refund fails, this raises: the order stays pending and the job is
            # listed as failed, rather than the order claiming a refund that didn't happen.
            if not payments_client.cancel(order_id):
                raise RuntimeError(f"could not refund {order_id}")
            conn.execute(
                """UPDATE orders SET status = 'cancelled', payment_status = 'refunded',
                   updated_at = now() WHERE id = %s""",
                (order_id,),
            )
            return False

        for item in items:
            conn.execute(
                "UPDATE products SET stock = stock - %s WHERE id = %s",
                (item["quantity"], item["product_id"]),
            )
        conn.execute(
            "UPDATE orders SET status = 'confirmed', updated_at = now() WHERE id = %s", (order_id,)
        )
        conn.execute(
            "INSERT INTO emails (order_id, kind) VALUES (%s, 'order_confirmation')", (order_id,)
        )
    return True
