"""Products, and the storefront notice."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from shoplab.common import db, flags

router = APIRouter()


class Product(BaseModel):
    id: str
    name: str
    description: str
    category: str
    price: int
    stock: int


class Storefront(BaseModel):
    notice: str | None


@router.get("/products")
def list_products(q: Annotated[str, Query(max_length=100)] = "") -> list[Product]:
    # Escape LIKE wildcards so that a search for "100%" means those characters.
    term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM products WHERE name ILIKE %s ORDER BY category, name", (f"%{term}%",)
        ).fetchall()
    return [Product(**row) for row in rows]


@router.get("/products/{product_id}")
def get_product(product_id: str) -> Product:
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM products WHERE id = %s", (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, "We couldn't find that product.")
    return Product(**row)


@router.get("/storefront")
def storefront() -> Storefront:
    if flags.is_on("B000"):
        notice = "Free delivery this week"
    else:
        notice = None
    return Storefront(notice=notice)
