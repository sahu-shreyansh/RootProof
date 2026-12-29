# ShopLab

The demo shop Rootproof investigates. This page describes what the code does today. For how to
run it, see the [README](../README.md).

What each planted bug is stays out of this page. It is in the
[flag registry](../shoplab/backend/shoplab/flags/registry.py) and
[`shoplab/bugs/`](../shoplab/bugs/), which an investigating agent must not read.

## Services

| Service | Port | What it does | Code |
| --- | --- | --- | --- |
| `frontend` | 3000 | Next.js shop. Forwards `/api/*` to the API, so the session cookie is same-origin | [`frontend/`](../shoplab/frontend/) |
| `api` | 8000 | Accounts, products, cart, coupons, checkout, order history | [`api/`](../shoplab/backend/shoplab/api/) |
| `payments` | 8001 | Mock provider. Can succeed, decline, error or time out (`PUT /config`). Keeps charges in memory | [`payments/`](../shoplab/backend/shoplab/payments/main.py) |
| `flags` | 8002 | One switch per planted bug, stored in Redis | [`flags/`](../shoplab/backend/shoplab/flags/main.py) |
| `worker` | | RQ worker: takes stock, confirms the order, records the email | [`worker/`](../shoplab/backend/shoplab/worker/) |
| `shoplab-seed` | | Runs once: creates the schema and test data | [`seed.py`](../shoplab/backend/shoplab/common/seed.py) |

PostgreSQL, Redis and the telemetry services are in
[`infra/compose.yaml`](../infra/compose.yaml). The shop's own services are in
[`shoplab/compose.yaml`](../shoplab/compose.yaml).

## Tables

Defined in [`schema.sql`](../shoplab/backend/shoplab/common/schema.sql). Money is in paise.

| Table | Holds |
| --- | --- |
| `users` | Accounts, with a password hash |
| `sessions` | Hashed session cookies and their expiry |
| `products` | Name, category, price and stock |
| `coupons` | Percent or fixed discount, minimum total, expiry |
| `cart_items` | One row per user and product, 1 to 99 |
| `orders` | Status, payment status, shipping details and totals |
| `order_items` | What was ordered, with the name and price at that time |
| `emails` | Confirmation emails, recorded and never sent |

## Orders

`status` and `payment_status` change together:

| `status` | `payment_status` | Reached when |
| --- | --- | --- |
| `pending` | `unpaid` | Checkout turns the cart into an order and empties the cart |
| `pending` | `paid` | The provider took the payment. A job is queued for the worker |
| `confirmed` | `paid` | The worker took the stock |
| `payment_failed` | `failed` | Declined, timed out or errored. The items go back in the cart |
| `cancelled` | `refunded` | Paid, but out of stock when the worker got to it |

The API charges the provider during the checkout request
([`orders.py`](../shoplab/backend/shoplab/api/orders.py)) and waits `PAYMENT_TIMEOUT_S`
(5 s by default). A decline returns 402. A timeout or provider error returns 502, after asking
the provider to cancel the charge
([`payments_client.py`](../shoplab/backend/shoplab/common/payments_client.py)). The worker's job
is safe to run twice ([`jobs.py`](../shoplab/backend/shoplab/worker/jobs.py)).

An order stays `pending` if nothing finishes it: for example when Redis is down as the job is
queued, or when the refund of an out-of-stock order fails. Nothing retries it.

## Bug flags

| ID | State |
| --- | --- |
| `B000` | Wiring check, not a bug: shows a notice on the storefront |
| `B001` to `B005` | Planted bugs. See [`shoplab/bugs/`](../shoplab/bugs/) |

`GET /flags` lists them, `PUT /flags/{id}` switches one and `POST /flags/reset` turns all off.
Shop code, in the backend ([`flags.py`](../shoplab/backend/shoplab/common/flags.py)) and on the
frontend's server ([`flags.ts`](../shoplab/frontend/lib/flags.ts)), asks for a flag by ID on every
use, so a switch applies to the next request. If the flag service can't be reached, the request
fails. The browser is never told of a flag. Every read is a plain `if`/`else`, which tests check.
The behaviour described on this page is the behaviour with all flags off.

## Telemetry

The API, payments and worker send traces and logs over OTLP to the
[collector](../infra/otel-collector.yaml), which passes traces to Tempo and logs to Loki. The
setup is in [`telemetry.py`](../shoplab/backend/shoplab/common/telemetry.py). The frontend and
the flag service send nothing, and flag reads are kept out of traces and logs.

- **Request ID.** The API makes a new `req_…` for every request (a client can't choose it) and
  returns it as `X-Request-ID`, with `X-Release-Version`. It is separate from the trace ID.
- **Propagation.** It travels in OpenTelemetry baggage, over HTTP to payments and inside the
  queued job to the worker, so one checkout is one trace.
- **Where to find it.** Spans have `request.id`; log lines have `request_id`.
- **Errors.** Logs, spans and stdout carry `exception.type`, `exception.message` and
  `exception.stacktrace`. The stack trace names file and function only, with no source text, no
  line numbers and no frames from the flag reader
  ([`tracebacks.py`](../shoplab/backend/shoplab/common/tracebacks.py)). A failed flag read
  says only that the configuration service is unavailable.
- **Database errors.** Error messages from the database can quote values, so a failed call raises
  `DatabaseError` with the kind of error and its SQLSTATE
  ([`db.py`](../shoplab/backend/shoplab/common/db.py)). Database spans carry no error message,
  and their SQL stops at its first quote. PostgreSQL's own log leaves out error lines
  ([`infra/compose.yaml`](../infra/compose.yaml)).
- **Business IDs.** Spans carry `user.id` and `order.id` where known. No names, emails or
  addresses are logged.
- **Release and environment.** Every span and log line carries the service's `service.version`
  and `deployment.environment.name` as resource attributes.

In Grafana (http://localhost:3001/explore):

```
{ span.request.id = "req_…" }                              # Tempo
{service_namespace="shoplab"} | request_id = "req_…"       # Loki
```

Grafana links a span to its logs and a log line to its trace
([`datasources.yaml`](../infra/grafana/datasources.yaml)). Span to logs has been tried by hand;
log to trace has not. [`scripts/smoke.py`](../scripts/smoke.py) checks the data behind them.
