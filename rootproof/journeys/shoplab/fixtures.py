"""Who and what the journeys may use: ShopLab's test accounts and products.

They repeat the shop's seed data, and a test keeps the two the same. All of it is made up.
The right amounts are worked out from it, never from the shop's own answers.
"""

from datetime import UTC, datetime

PASSWORD = "shoplab-demo"  # noqa: S105
NEW_EMAIL = "new.customer@shoplab.test"
ADDRESS = "12 Lake Road, Pune"

ACCOUNTS = {
    "u_asha": ("asha@shoplab.test", "Asha Rao"),
    "u_ben": ("ben@shoplab.test", "Ben Carter"),
    "u_nora": ("nora@shoplab.test", "Nora O'Brien"),
}

PRODUCTS = {
    "p_mug": "Stoneware mug",
    "p_teapot": "Glass teapot",
    "p_board": "Acacia chopping board",
    "p_pan": "Cast iron pan",
    "p_towels": "Linen tea towels",
    "p_lamp": "Desk lamp",
    "p_notebook": "Dotted notebook",
    "p_pen": "Brass pen",
    "p_stand": "Laptop stand",
    "p_mat": "Felt desk mat",
    "p_backpack": "Canvas backpack",
    "p_bottle": "Steel water bottle",
    "p_pouch": "Cable pouch",
    "p_umbrella": "Compact umbrella",
    "p_blanket": "Cotton throw blanket",
    "p_candle": "Sandalwood candle",
    "p_planter": "Terracotta planter",
    "p_clock": "Wall clock",
}

PRICES = {  # paise
    "p_mug": 44900,
    "p_teapot": 129900,
    "p_board": 89900,
    "p_pan": 219900,
    "p_towels": 64900,
    "p_lamp": 179900,
    "p_notebook": 39900,
    "p_pen": 99900,
    "p_stand": 249900,
    "p_mat": 119900,
    "p_backpack": 349900,
    "p_bottle": 84900,
    "p_pouch": 54900,
    "p_umbrella": 74900,
    "p_blanket": 199900,
    "p_candle": 69900,
    "p_planter": 59900,
    "p_clock": 149900,
}

# code: (kind, value, smallest subtotal in paise, expires at)
COUPONS = {
    "WELCOME10": ("percent", 10, 0, None),
    "FLAT200": ("fixed", 20000, 100000, None),
    "SUMMER25": ("percent", 25, 0, "2026-09-01T00:00:00Z"),
}


def amounts(product: str, quantity: int, code: str = "") -> tuple[int, int]:
    """The total and the undiscounted total of a cart holding one product, in paise."""
    subtotal = PRICES[product] * quantity
    kind, value, smallest, expires = COUPONS.get(code.strip().upper(), ("fixed", 0, 0, None))
    expired = expires is not None and datetime.fromisoformat(expires) <= datetime.now(UTC)
    if expired or subtotal < smallest:
        return subtotal, subtotal
    off = subtotal * value // 100 if kind == "percent" else value
    return subtotal - min(off, subtotal), subtotal
