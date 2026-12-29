"""Create the ShopLab schema and seed data. Does nothing if the data is already there."""

import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from psycopg import Connection

from shoplab.common import db
from shoplab.common.passwords import hash_password

log = logging.getLogger("shoplab.seed")

# Test accounts on a public demo shop, so this password is not a secret.
SEED_PASSWORD = "shoplab-demo"  # noqa: S105
# Fixed, so that two seeded databases are identical row for row.
SEED_SALT = b"shoplab-seed"
SEED_TIME = datetime(2026, 1, 1, tzinfo=UTC)

USERS = [
    ("u_asha", "asha@shoplab.test", "Asha Rao"),
    ("u_ben", "ben@shoplab.test", "Ben Carter"),
    ("u_nora", "nora@shoplab.test", "Nora O'Brien"),
]

# id, name, description, category, price in paise, stock
PRODUCTS = [
    ("p_mug", "Stoneware mug", "Holds 350 ml. Dishwasher safe.", "Kitchen", 44900, 500),
    ("p_teapot", "Glass teapot", "One litre, with a steel infuser.", "Kitchen", 129900, 120),
    ("p_board", "Acacia chopping board", "Oiled, with a juice groove.", "Kitchen", 89900, 200),
    ("p_pan", "Cast iron pan", "26 cm, ready seasoned.", "Kitchen", 219900, 80),
    ("p_towels", "Linen tea towels", "Set of three.", "Kitchen", 64900, 300),
    ("p_lamp", "Desk lamp", "Warm to cool light, five levels.", "Office", 179900, 150),
    ("p_notebook", "Dotted notebook", "A5, 192 pages, lies flat.", "Office", 39900, 800),
    ("p_pen", "Brass pen", "Refillable, medium nib.", "Office", 99900, 250),
    ("p_stand", "Laptop stand", "Folds flat. Fits 11 to 16 inch.", "Office", 249900, 90),
    ("p_mat", "Felt desk mat", "80 by 30 cm, non-slip back.", "Office", 119900, 180),
    ("p_backpack", "Canvas backpack", "20 litres, padded laptop sleeve.", "Travel", 349900, 70),
    ("p_bottle", "Steel water bottle", "750 ml, cold for 24 hours.", "Travel", 84900, 400),
    ("p_pouch", "Cable pouch", "Six loops and a zip pocket.", "Travel", 54900, 350),
    ("p_umbrella", "Compact umbrella", "Opens to 98 cm.", "Travel", 74900, 220),
    ("p_blanket", "Cotton throw blanket", "130 by 170 cm.", "Home", 199900, 110),
    ("p_candle", "Sandalwood candle", "Burns for about 40 hours.", "Home", 69900, 260),
    ("p_planter", "Terracotta planter", "18 cm, with saucer.", "Home", 59900, 190),
    ("p_clock", "Wall clock", "Silent sweep, 30 cm.", "Home", 149900, 5),
]

COUPONS = [
    ("WELCOME10", "percent", 10, 0, None),
    ("FLAT200", "fixed", 20000, 100000, None),
    ("SUMMER25", "percent", 25, 0, "2026-09-01T00:00:00Z"),  # expired
]


def create_and_fill(conn: Connection) -> None:
    conn.execute(Path(__file__).with_name("schema.sql").read_text())
    fill(conn)


def fill(conn: Connection) -> None:
    """Put the seed rows into empty tables."""
    password_hash = hash_password(SEED_PASSWORD, SEED_SALT)
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO users (id, email, name, password_hash, created_at)
               VALUES (%s, %s, %s, %s, %s)""",
            [(*user, password_hash, SEED_TIME) for user in USERS],
        )
        cur.executemany("INSERT INTO products VALUES (%s, %s, %s, %s, %s, %s)", PRODUCTS)
        cur.executemany("INSERT INTO coupons VALUES (%s, %s, %s, %s, %s)", COUPONS)


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    with db.transaction() as conn:
        if conn.execute("SELECT to_regclass('public.products') AS t").fetchone()["t"]:
            log.info("already seeded")
            return
        create_and_fill(conn)
    log.info("seeded %d users, %d products", len(USERS), len(PRODUCTS))


if __name__ == "__main__":
    main()
