# Handoff: state of week 1 on 2026-12-29

The first part of week 1 was built in a cloud session, outside this repo, and unpacked here.
Work continues in Claude Code. Delete this file when week 1 is finished.

## Week 1 tasks

| Task | State | Left to do |
| --- | --- | --- |
| Windows setup (WSL2, Docker, tools) | Not known | By hand, on the laptop |
| Public repo, layout, README, licence | Files done | First push |
| `CLAUDE.md`, `docs/spec.md`, `docs/decisions.md` | Done | |
| CI and secret scanning | Written, never run on GitHub | Push, then see the checks pass. Require them on `main` in the branch protection settings, or a failing pull request can still be merged. Open a pull request with a fake key to prove it is blocked |
| Docker Compose base | Done | |
| ShopLab API, schema and seed data | Done | |
| ShopLab frontend (Next.js) | **Not started** | All of it |
| Mock payment provider | Done | |
| Orders worker | Done | |
| OpenTelemetry to Tempo and Loki | Done | Look at one checkout in Grafana yourself |
| Bug flag service | Done | The bugs themselves are week 2 |
| Cloud VM | Not started | Needs an account. The same `make up` should work there |
| `docs/shoplab.md` | **Not started** | All of it |
| `docs/design/v1.md` | **Not started** | Settle the questions below. Review it before week 2 |

## What was tested, and what was not

Tested in a Linux container with Docker:

- `pytest`: 44 tests passed, against real PostgreSQL and Redis.
- `scripts/smoke.py` passed against the full Compose stack. It covers a purchase going from
  pending to confirmed, one trace across the API, payments and worker, matching logs in Loki,
  a forced payment timeout, and a flag that takes effect on the next request.
- Grafana reaches both Tempo and Loki.
- The gitleaks version that CI uses reports a planted fake key, and finds nothing in these files.

Not tested:

- Anything on Windows or WSL2.
- The GitHub Actions workflow and the pre-commit hook.
- A plain `docker compose build`. The image was built from the same Dockerfile, but with extra
  proxy settings that the cloud container needed.
- Clicking from a trace to its logs, and back, in the Grafana screens.

## Next, in order

1. `make setup`, `make up`, `make test`, `make smoke`. Fix whatever differs on this machine.
2. First push, then the CI task above.
3. The frontend: sign-up, search, product, cart, checkout and order history. Done when a full
   purchase works in the browser.
4. `docs/shoplab.md`.
5. `docs/design/v1.md`.

Notes for the frontend:

- Node 20, which the plan names, reached end of life in April 2026. Use Node 24.
- The session is an HttpOnly cookie, so serve the API from the frontend's own origin. A Next.js
  rewrite from `/api/*` to `http://api:8000` does it, and no CORS setup is needed.
- An order comes back as `pending`. The order page has to poll until the worker confirms it.
- Every response carries `X-Request-ID` and `X-Release-Version`.
- Add the service to `shoplab/compose.yaml`, on port 3000. Add its lint and build to CI.

## Questions the v1 design must settle

The spec is unclear or contradicts itself on these.

1. **How does an agent switch off a suspected cause without being told the answer?** A tool that
   lists flags names the bugs. One option: the agent names the file and function it suspects,
   and the server switches the flag there, or answers that there is none.
2. **What must an agent not see?** `shoplab/bugs/`, `bench/` and the flag registry hold the
   answers. `repo.locate` has to exclude them. An agent working in a clone of this repo could
   still open them, so benchmark runs need a workspace without them.
3. **How do findings per environment become one outcome label?** A case can be verified in
   staging and unverified in production. One option: the label is the strongest finding and is
   always shown with its environment.
4. **`browser.explore` or low-level browser tools?** The tool list names `browser.explore`, but
   Rootproof makes no model calls, so only navigate, click, type, snapshot and screenshot fit.
5. **Tool names.** The spec writes `case.create`. MCP allows dots, but some hosts, such as
   Cursor, have trouble with them. `case_create` is safer.
6. **Table name.** `case` is a reserved word in SQL. `cases` avoids quoting it everywhere.

## Known limits of the shop

- If Redis is down at the moment an order is paid, the order stays pending and nothing retries it.
- The mock payment provider keeps charges in memory, so a restart forgets them.
