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
| `flags` | 8002 | One switch per planted bug, stored in Redis. Also resets the shop | [`flags/`](../shoplab/backend/shoplab/flags/main.py) |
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

## Reset

`uv run rootproof reset` puts the shop's data back to the start
([`control.py`](../shoplab/backend/shoplab/flags/control.py)): every table emptied and seeded
again, identity counters restarted, jobs deleted, flags off, payments back to their defaults and
their charges forgotten. Telemetry, MinIO and the running services are left as they are.
`uv run rootproof fingerprint` prints a digest of each of those parts, and `make reset-check`
shows on the running stack that two resets give identical ones.

- **One run at a time.** A reset needs the run lock, which its holder keeps renewing. A reset by
  hand waits for it (`--wait`, 180 s by default). `make smoke` and `make e2e` don't take it, so
  don't reset while they run.
- **A running job** is waited for, up to 30 s. If it doesn't finish, nothing is changed. The job
  of a worker that died is discarded. The queue is resumed whether or not the reset works.
- **Limit:** a request still running from a run that was killed can write after a reset.
- **Payment outcome.** A reset can also set how the payment provider answers.
- **Scenario.** A reset switches on the scenario's flags and stops its services, and refuses one
  that is unknown, not planted or can't be stopped before changing anything.
- **Stopped services.** So far only the orders worker can be stopped. A keeper
  ([`keeper.py`](../shoplab/backend/shoplab/flags/keeper.py)) runs the worker in its container and
  ends it while a run has it stopped. The stop lasts only as long as the run lock: the worker is
  back a few seconds after the run ends, or about 30 s after its server died. Jobs left from
  while it was stopped are dropped, so an order that stayed pending stays so.
- **Server side only.** No browser calls the reset or the lock.

## Journeys

Five scripted journeys ([`rootproof/journeys/shoplab/`](../rootproof/journeys/shoplab/)):
`sign_up`, `search`, `add_to_cart`, `checkout` and `order_history`. Each run takes the run lock,
resets the shop, uses a fresh browser and checks at the end that it still holds the lock. Its
result is `pass`, `fail` or `error`, with the order ID and every `X-Request-ID` it caused.

An assertion (`--assert`, in the form in [`docs/design/v1.md`](design/v1.md)) is checked at a fixed
point in the journey, before the journey's own checks, and the run stops there. `fail` means the
named failure was seen. For example, this fails when nothing confirms a paid order:

```bash
uv run rootproof journey checkout --assert \
  '{"check": "order_status", "expect": "confirmed", "fails_when": "pending", "within_s": 20}'
```

`make journeys` also runs the five flag records in [`bugs/`](../shoplab/bugs/), with each flag off
and on, and the stopped worker (`S001`).

`make journeys` runs them all on both screen sizes, each run in a browser container of its own
that reaches only the shop's pages. For one of them, with the stack up:
`uv run rootproof journey checkout --device mobile --coupon WELCOME10 --json`.
A run leaves the shop as it ended, including its payment outcome, until the next reset.

## Telemetry

The API, payments and worker send traces and logs over OTLP to the
[collector](../infra/otel-collector.yaml), which passes traces to Tempo and logs to Loki. The
setup is in [`telemetry.py`](../shoplab/backend/shoplab/common/telemetry.py). The frontend and
the flag service send nothing, and flag reads are kept out of traces and logs. Requests that set up
the payment provider (`/config…`) leave no span and no log line.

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
