"""The cart, coupons and price calculation."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from psycopg import Connection
from pydantic import BaseModel, Field

from shoplab.api.auth import CurrentUser
from shoplab.common import db, flags

router = APIRouter()


class Quantity(BaseModel):
    quantity: int = Field(ge=1, le=99)


class CartLine(BaseModel):
    product_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


class Cart(BaseModel):
    items: list[CartLine]
    coupon_code: str | None
    subtotal: int
    discount: int
    total: int


class Coupon(BaseModel):
    code: str
    kind: str
    value: int
    min_total: int


def find_coupon(conn: Connection, code: str) -> Coupon:
    if flags.is_on("B003"):
        wanted = code.strip()
    else:
        wanted = code.strip().upper()
    row = conn.execute(
        """SELECT code, kind, value, min_total FROM coupons
           WHERE code = %s AND (expires_at IS NULL OR expires_at > now())""",
        (wanted,),
    ).fetchone()
    if not row:
        raise HTTPException(422, "This coupon isn't valid.")
    return Coupon(**row)


def price_cart(conn: Connection, user_id: str, coupon_code: str | None) -> Cart:
    """Price the user's cart, locking it so that two checkouts can't use the same items."""
    rows = conn.execute(
        """SELECT c.product_id, p.name, p.price AS unit_price, c.quantity,
                  p.price * c.quantity AS line_total
           FROM cart_items c JOIN products p ON p.id = c.product_id
           WHERE c.user_id = %s ORDER BY p.name FOR UPDATE OF c""",
        (user_id,),
    ).fetchall()
    items = [CartLine(**row) for row in rows]
    if flags.is_on("B004"):
        subtotal = sum(item.unit_price * min(item.quantity, 9) for item in items)
    else:
        subtotal = sum(item.line_total for item in items)
    discount = 0
    code = None
    if coupon_code and coupon_code.strip():
        coupon = find_coupon(conn, coupon_code)
        if subtotal < coupon.min_total:
            raise HTTPException(
                422, f"This coupon needs a cart of at least ₹{coupon.min_total // 100}."
            )
        code = coupon.code
        amount = subtotal * coupon.value // 100 if coupon.kind == "percent" else coupon.value
        discount = min(amount, subtotal)
    return Cart(
        items=items,
        coupon_code=code,
        subtotal=subtotal,
        discount=discount,
        total=subtotal - discount,
    )


@router.get("/cart")
def get_cart(user: CurrentUser, coupon: Annotated[str | None, Query(max_length=40)] = None) -> Cart:
    with db.transaction() as conn:
        return price_cart(conn, user.id, coupon)


@router.put("/cart/items/{product_id}")
def set_quantity(product_id: str, body: Quantity, user: CurrentUser) -> Cart:
    with db.transaction() as conn:
        product = conn.execute("SELECT stock FROM products WHERE id = %s", (product_id,)).fetchone()
        if not product:
            raise HTTPException(404, "We couldn't find that product.")
        if product["stock"] < body.quantity:
            raise HTTPException(409, f"Only {product['stock']} left in stock.")
        conn.execute(
            """INSERT INTO cart_items VALUES (%s, %s, %s)
               ON CONFLICT (user_id, product_id) DO UPDATE SET quantity = EXCLUDED.quantity""",
            (user.id, product_id, body.quantity),
        )
        return price_cart(conn, user.id, None)


@router.delete("/cart/items/{product_id}")
def remove_item(product_id: str, user: CurrentUser) -> Cart:
    with db.transaction() as conn:
        conn.execute(
            "DELETE FROM cart_items WHERE user_id = %s AND product_id = %s", (user.id, product_id)
        )
        return price_cart(conn, user.id, None)


@router.get("/coupons/{code}")
def get_coupon(code: str) -> Coupon:
    with db.transaction() as conn:
        return find_coupon(conn, code)
