-- ShopLab schema. Money is stored in paise (1/100 rupee) as integers.

CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE users (
    id            text PRIMARY KEY,
    email         text NOT NULL UNIQUE,  -- stored lowercase
    name          text NOT NULL,
    password_hash text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sessions (
    token_hash text PRIMARY KEY,         -- SHA-256 of the cookie value
    user_id    text NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE TABLE products (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL,
    category    text NOT NULL,
    price       integer NOT NULL CHECK (price > 0),
    stock       integer NOT NULL CHECK (stock >= 0)
);
CREATE INDEX products_name_search ON products USING gin (name gin_trgm_ops);

CREATE TABLE coupons (
    code        text PRIMARY KEY CHECK (code = upper(code)),
    kind        text NOT NULL CHECK (kind IN ('percent', 'fixed')),
    value       integer NOT NULL CHECK (value > 0),  -- percent, or paise when fixed
    min_total   integer NOT NULL DEFAULT 0,
    expires_at  timestamptz
);

CREATE TABLE cart_items (
    user_id    text NOT NULL REFERENCES users ON DELETE CASCADE,
    product_id text NOT NULL REFERENCES products,
    quantity   integer NOT NULL CHECK (quantity BETWEEN 1 AND 99),
    PRIMARY KEY (user_id, product_id)
);

CREATE TABLE orders (
    id             text PRIMARY KEY,
    user_id        text NOT NULL REFERENCES users,
    -- pending: placed, waiting for payment or for the worker
    -- confirmed: paid and stock taken
    -- payment_failed: not paid; the cart was put back
    -- cancelled: paid, but out of stock; refunded
    status         text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'confirmed', 'payment_failed', 'cancelled')),
    payment_status text NOT NULL DEFAULT 'unpaid'
                   CHECK (payment_status IN ('unpaid', 'paid', 'failed', 'refunded')),
    shipping_name    text NOT NULL,
    shipping_address text NOT NULL,
    coupon_code    text REFERENCES coupons,
    subtotal       integer NOT NULL,
    discount       integer NOT NULL,
    total          integer NOT NULL CHECK (total >= 0),
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX orders_by_user ON orders (user_id, created_at DESC);

CREATE TABLE order_items (
    order_id   text NOT NULL REFERENCES orders ON DELETE CASCADE,
    product_id text NOT NULL REFERENCES products,
    name       text NOT NULL,            -- as it was when ordered
    unit_price integer NOT NULL,
    quantity   integer NOT NULL,
    PRIMARY KEY (order_id, product_id)
);

-- Confirmation emails are recorded here, never sent.
CREATE TABLE emails (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id   text NOT NULL REFERENCES orders ON DELETE CASCADE,
    kind       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (order_id, kind)
);
