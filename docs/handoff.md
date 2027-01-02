# Handoff: state of week 1 on 2026-12-29

The first part of week 1 was built in a cloud session, outside this repo, and unpacked here.
Work continues in Claude Code. Delete this file when week 1 is finished.

## Week 1 tasks

| Task | State | Left to do |
| --- | --- | --- |
| Windows setup (WSL2, Docker, tools) | Done | |
| Public repo, layout, README, licence | Done | |
| `CLAUDE.md`, `docs/spec.md`, `docs/decisions.md` | Done | |
| CI and secret scanning | Done: all checks pass, `main` requires them, and pull request #1 with a fake key was blocked | |
| Docker Compose base | Done | |
| ShopLab API, schema and seed data | Done | |
| ShopLab frontend (Next.js) | Done | Buy something at http://localhost:3000 yourself |
| Mock payment provider | Done | |
| Orders worker | Done | |
| OpenTelemetry to Tempo and Loki | Done | |
| Bug flag service | Done | |
| Cloud VM | Postponed | Week 2 doesn't need it. Needs an account; the same `make up` should work there |
| `docs/shoplab.md` | Done | |
| `docs/design/v1.md` | Done: reviewed | |

## What was tested, and what was not

Tested in a Linux container with Docker:

- `pytest`: 44 tests passed, against real PostgreSQL and Redis.
- `scripts/smoke.py` passed against the full Compose stack. It covers a purchase going from
  pending to confirmed, one trace across the API, payments and worker, matching logs in Loki,
  a forced payment timeout, and a flag that takes effect on the next request.
- Grafana reaches both Tempo and Loki.
- The gitleaks version that CI uses reports a planted fake key, and finds nothing in these files.

Tested later on 2026-12-29:

- Windows without WSL2: `make setup`, `make up` (a plain image build), `make test`, `make lint` and
  `make smoke` passed. The tests took 440 s, against 13 s in a Linux container, because traffic
  from Windows into Docker is slow.
- GitHub Actions and the pre-commit hook.

Tested in WSL2 on 2026-12-29:

- `make setup`, `make up`, `make test`, `make lint` and `make smoke`. The tests took 11 s.
- `make lint-web`, and `make e2e` with 20 browser tests. They cover a purchase from sign-up to
  confirmed at desktop and mobile sizes, coupons, and declined and timed-out payments.

Checked by hand in Grafana on 2026-12-29:

- Clicking from a trace to its logs works.

Not tested:

- Clicking from a log line back to its trace, in the Grafana screens.

## Week 2

Done: `B000` to `B005` are planted behind flags. `shoplab/bugs/by-hand.md` says how to see each,
and `shoplab/bugs/` holds a ground-truth record for `B001` to `B005`.

## Next, in order

1. The MCP server, in five pull requests, all written: the server, the checks on every call,
   masking and the case and evidence tools; reproducing (journeys, hypotheses, findings and
   `rootproof scenario`); telemetry and code (`traces_query`, `logs_query`, `release_at`,
   `repo_locate`); `cause_verify`, with recovery of a case left in `verifying`; and challenges
   and `case_finish`, with `rootproof report`. Not built from the design: `case_ask` and the
   `browser_*` tools, both later work. Run `rootproof migrate` (or `make up`) after
   pulling.
   `cause_verify` switches the planted flags and the orders worker.
   `repo_locate` reads this repository with flag branches visible, and passes on no commit
   message. The generated copy, due before the week 4 benchmark, replaces both.
   `rootproof reset`, the five journeys, their assertions (`make journeys`) and the Rootproof
   tables (`rootproof migrate`) are done.
   `case new --screenshot` is in the design but not built yet.
2. The "Short-lived Docker worker" row is done: each browser run has containers of its own that
   reach only the shop's pages ([design](design/v1.md#the-browsers-containers)). It needs Docker
   28.0. `tests/journeys/test_isolation.py` and `test_containers.py` check it on real containers.
   For packaging (week 5): a server shipped as a Docker image would need the Docker socket.
3. The second cause, the orders worker being down, is done: `rootproof scenario set --stop worker`,
   a reset that applies it, and a `{service}` suspect in `cause_verify`.
   `tests/journeys/test_services.py` tells it apart from the payment timeout on the real stack.
   After pulling, `make up` rebuilds the worker, which now runs under a keeper.
4. The four agents are built for Claude Code, in `plugins/claude-code/`
   ([design](design/v1.md#the-claude-code-plugin), [how to run it](../README.md#connect-an-agent)):
   the lead's skill, the evidence agent, the reproducer and the skeptic, the one-agent fallback, and
   the skill version, host and model on each case. `test_plugin.py` and `test_agents.py` check them
   without a model; `scripts/agent_runs.py` runs the real ones. Raise the version in `plugin.json`
   and in the skill with every change to either, since results of two versions can't be mixed.
   42 real runs on version 0.1.0 were all right, with four agents and with one:
   [results and why they say little about real bugs](results/agent-runs-0.1.0.md). Next: the generated
   copy of the code, so that a planted bug's correct path is not beside it, and harder cases, without
   which four agents can't be compared with one. With the next skill version, tell the evidence agent
   to stop sooner when a complaint gives it nothing to look up.
   Codex is week 4. Not built: `case_ask` and the `browser_*` tools, so no agent file lists them.

Notes on the frontend:

- Don't run `make e2e` and `make smoke` at the same time. Both change the payment mode, which the
  whole shop shares.
- Browser tests buy from the running shop, so they create accounts and orders and use up stock.
  `make wipe` and then `make up` starts afresh.
- The Playwright version is in `package.json`, `pyproject.toml` and the `Makefile`. A test checks
  that they match.

## Known limits of the shop

- If Redis is down at the moment an order is paid, the order stays pending and nothing retries it.
- The mock payment provider keeps charges in memory, so a restart forgets them.
- A crash while a service is still importing, before telemetry is set up, prints an ordinary
  Python traceback to `docker compose logs`. No flag is read at that stage.
- PostgreSQL logs no error lines, to keep customers' names out of its log. To debug a query,
  drop `log_min_messages` from `infra/compose.yaml` for a while, using made-up data only.
