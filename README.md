# Rootproof

Rootproof turns a vague report that something is broken into a verified, evidence-backed
answer an engineer can act on. When it cannot verify one, it says so.

The goal: take a customer complaint such as "something went wrong when I tried to buy",
reproduce the failure, link it to the exact trace, logs and code, prove the cause by switching it
off, and write the engineering report. The reasoning runs in your own Claude Code or Codex;
Rootproof supplies the tools and keeps the evidence. It makes no AI calls of its own.

## Status

Early development. **In Claude Code, `/rootproof:investigate` takes a complaint to a finished report
with four agents, on the demo shop.** It is not packaged for installing yet.

**Works today**

- ShopLab, a demo shop with five planted bugs, each behind a flag that is off by default.
- Traces and logs from the shop in Tempo and Loki, viewed in Grafana.
- A reset that puts the shop's data back to the start.
- Five scripted customer journeys, on desktop and mobile screen sizes.
- Assertions that tell a specific failure (`fail`) apart from a broken run (`error`).
- Rootproof's database tables and their migrations. The database itself keeps tenants apart, lets
  events only be added, and lets the scenario be set but not read back.
- Rootproof's MCP server: an agent can create or open a case, store its
  reading of the complaint and read the case's evidence. Every call is checked, counted and
  recorded, and personal data is masked.
- Reproducing a failure through those tools: an agent runs a journey against an assertion, the
  server keeps the run as evidence and works out whether the failure was reproduced, and the
  agent records possible causes. It never sees which bug was switched on.
- Reading what happened: an agent follows a request, order or trace ID to its traces and logs,
  asks which release was running, and finds the code. It sees only its own test runs and the
  reporter's requests, with personal data masked.
- Verifying a cause: the server runs a test that failed with the suspected cause on, off and on
  again, and only fail, pass, fail verifies it. The agent never sees or sets a switch.
- The Claude Code plugin: a skill for the lead investigator, and an evidence agent, a reproducer and
  a skeptic that it starts. Without subagents, one agent does every job. Each case keeps the skill's
  version, the host and the model.
- Finishing a case: a cause has to be challenged and every challenge answered, the server works
  out the outcome, and the report is saved for a person to read.

**Planned, not built**

- Complaint intake, a "Report a problem" button and exploring the shop beyond the scripted
  journeys.
- A readable report page, the dashboard and reviews. Today `rootproof report` prints JSON.
- A benchmark, Codex support and packaging.
- Release testing, production alerts and support tickets (versions 2 to 4).

## How it works

This is the [design](docs/design/v1.md). It works in Claude Code. Codex is not supported yet.

Four agents run inside your own Claude Code or Codex and share one case and one budget:

| Agent | Job |
| --- | --- |
| Lead investigator | Reads the complaint, decides what to check, states causes and finishes the case |
| Evidence agent | Finds what the traces, logs and code show |
| Reproducer | Makes the failure happen in staging and saves the test |
| Skeptic | Challenges the claimed cause before the report can name it |

The agents do the reasoning. The server records the evidence and decides the outcome. A cause
counts as verified only through the server's cause check, which uses no AI: it runs the saved
test with the suspected cause on, off and on again, and the failure has to follow it.

## Run ShopLab

ShopLab is deliberately buggy and must never be reachable from outside this machine.

You need Git, Docker Engine 28.0 or newer, [uv](https://docs.astral.sh/uv/), Node 24 and `make`.
On Windows, use WSL2 and keep the repo in the Linux filesystem (for example `~/code`), not under
`/mnt/c`.

```sh
make setup   # install Python and frontend dependencies, and the git hooks
make up      # build and start everything, and create Rootproof's tables
```

The first `make up` also downloads the Playwright browser image, about 2 GB, and builds
Rootproof's browser image from it.

If you used an earlier version, `docker rm -f rootproof-browser-1` removes the browser service
that the stack no longer has.

| Address | What it is |
| --- | --- |
| http://localhost:3000 | ShopLab, the shop itself |
| http://localhost:8000/docs | ShopLab API |
| http://localhost:8001/docs | Mock payment provider |
| http://localhost:8002/docs | Flag service. It holds the answers, so an investigating agent must not reach it |
| http://localhost:3001/explore | Grafana, for traces (Tempo) and logs (Loki) |
| http://localhost:9001 | MinIO console |

Rootproof keeps its cases in its own PostgreSQL server, on port 5433, apart from the shop's.

Everything listens on localhost only. The default passwords are for local use. The MinIO console
takes `rootproof` and `rootproof-local`; [`.env.example`](.env.example) shows what you can change.

The seeded test accounts are `asha@shoplab.test`, `ben@shoplab.test` and `nora@shoplab.test`,
all with the password `shoplab-demo`. The coupons are `WELCOME10` and `FLAT200`.

```sh
# Make the mock provider decline every payment, then put it back.
curl -X PUT localhost:8001/config -H 'content-type: application/json' -d '{"mode":"decline"}'
curl -X POST localhost:8001/config/reset
```

## Connect an agent

`make up` first. Then start Claude Code with the plugin, from the repository:

```sh
export ROOTPROOF_DATABASE_URL=postgresql://rootproof_app:rootproof-app-local@localhost:5433/rootproof
claude --plugin-dir plugins/claude-code
```

and give it a complaint, or the ID of a case:

```
/rootproof:investigate My order still says pending. I paid an hour ago.
```

It takes several minutes and resets the shop. The lead runs in your session and starts the other
three agents, one at a time. To do it with one agent, add `--disallowedTools Agent`: the report then
says `single`. The plugin brings Rootproof's server with it. For the tools alone, without the skill:

```sh
claude mcp add rootproof \
  --env ROOTPROOF_DATABASE_URL=postgresql://rootproof_app:rootproof-app-local@localhost:5433/rootproof \
  --transport stdio -- uv run --directory "$PWD" rootproof mcp
```

`scripts/agent_runs.py` runs the real agents on a planted case, in a new session in an empty folder,
and appends what came of it to a file. It uses your Claude plan. In
[42 development runs](docs/results/agent-runs-0.1.0.md) on the planted bugs every cause was found, by
four agents and by one. Planted bugs are easier to spot than real ones, so this is no measure of how it
would do on yours.

The tools are:

| For | Tools |
| --- | --- |
| The case | `case_create`, `case_open`, `case_get`, `case_set_hypothesis` |
| Reproducing | `journey_list`, `journey_run` |
| Possible causes | `hypothesis_record`, `hypothesis_update`, `hypothesis_withdraw`, `cause_verify` |
| Challenges and finishing | `challenge_record`, `challenge_answer`, `case_finish` |
| Telemetry and code | `traces_query`, `logs_query`, `release_at`, `repo_locate` |
| Evidence | `evidence_list`, `evidence_get` |

Every test run has [a browser of its own in Docker](#the-browser-in-a-test-run), so the user who
runs `rootproof mcp` must be allowed to use `docker`.

`journey_run` and `cause_verify` reset the shop, so anything done in it by hand is lost.
`journey_run` can take over a minute, and `cause_verify`, which makes up to three runs, a few
minutes. A case has three verifications. It finds what can be switched, planted bugs and the
orders worker, in `shoplab/bugs/`, under `ROOTPROOF_REPO` if that is set.

`case_finish` ends a case. Read its report with
`uv run rootproof report <case_id>` (with `ROOTPROOF_DATABASE_URL` set as below). The `case_ask`
and `browser_*` tools in the design are not built.

To make a case for a complaint yourself, run this in your own terminal:

```sh
export ROOTPROOF_DATABASE_URL=postgresql://rootproof_app:rootproof-app-local@localhost:5433/rootproof
uv run rootproof scenario set --flag B001   # the planted bug that test runs will have
uv run rootproof case new --reporter u_asha --text "My order stays pending after I pay"
```

It prints the case ID, which you give the agent to open. A case keeps the scenario that was set
when it was made. `rootproof scenario clear` switches everything off for the cases made after. The URL is the local default; see
`.env.example` for the other settings.

`traces_query` and `logs_query` find a new request by its log lines. They wait
`ROOTPROOF_TRACE_WAIT_S` seconds (10 by default) for one that has not arrived and then say it is
not there yet. A search by order ID or by time can lag about half a minute behind. They read Tempo
and Loki at `TEMPO_URL` and `LOKI_URL` (the local stack by default). `repo_locate` reads this
repository (`ROOTPROOF_REPO` points elsewhere) and **shows both sides of each flag branch**, so
its results are for development only.

## The browser in a test run

Each run starts two containers and a network of their own, and removes them afterwards:

- the **browser**, on an internal network that this machine is not on either;
- a **relay**, which forwards the browser to the shop's pages, and Rootproof to the browser.

The browser can open the shop's pages and, through them, its API. It can't reach the flag
service, the databases, Redis, Tempo, Loki, this machine or the internet. Other containers on the
shop's network can't drive it: its server asks for a secret that is new for every run. If Docker is missing,
too old or can't start them, the run is an `error` that says why. There is no other browser to
fall back to. Starting and removing them adds about 4 seconds to a run.

Two settings say where the shop is. Whoever runs Rootproof sets them; no tool can.

| Setting | Default | What it is |
| --- | --- | --- |
| `ROOTPROOF_SHOP_NETWORK` | `rootproof_default` | The shop's Docker network |
| `ROOTPROOF_SHOP_TARGET` | `frontend:3000` | The shop's pages on that network |

**Being allowed to use `docker` is as good as being root on the machine.** Rootproof runs fixed
`docker` commands, and nothing an agent sends is part of them.

If the server is killed, the containers end within seconds. Their empty network stays until a
later run finds it more than 10 minutes old and removes it.

## Commands

Run them from the repo. "Erases shop data" means accounts, carts and orders go back to the seed
data and every flag is switched off. It never touches Rootproof's database.

### Run and stop

| Command | What it does | Data |
| --- | --- | --- |
| `make setup` | Install dependencies and git hooks | Kept |
| `make up` | Build and start everything, and bring Rootproof's database up to date | Kept |
| `make down` | Stop everything | Kept |
| `make wipe` | Stop everything and delete the local data | **Erases everything**: shop, Rootproof's cases, traces, logs and files |

### Test and check

| Command | What it does | Data |
| --- | --- | --- |
| `make test` | Python tests. Starts PostgreSQL and Redis if needed | Kept: they use separate test databases |
| `make lint` | Check Python style | Kept |
| `make format` | Fix Python style; rewrites source files | Kept |
| `make lint-web` | Lint, type check and unit test the frontend | Kept |
| `make browser-image` | Build the image for test runs' browsers. `make up` does this for you | Kept |
| `make secrets` | Scan the git history for secrets | Kept |
| `make smoke` | On the running stack: buy something, make a payment fail, check the trace and logs | Adds an order; switches flags off |
| `make e2e` | Browser tests against the running stack | Adds accounts and orders; changes flags and payment settings |
| `make reset-check` | Check that two resets give identical data | **Erases shop data** |
| `make journeys` | Journey tests, then all five journeys on both screen sizes. Takes about 23 minutes in GitHub Actions, and longer on a WSL2 laptop | **Erases shop data** |

`make smoke`, `make e2e` and `make journeys` need `make up` first. Run one of them at a time.

### The `rootproof` command

Prefix each with `uv run`.

| Command | What it does | Data |
| --- | --- | --- |
| `rootproof migrate` | Create or update Rootproof's tables. `make up` does this for you | Kept |
| `rootproof mcp` | Serve the tools to one agent session. The agent host starts it | Kept |
| `rootproof report <case_id>` | Print a finished case's report | Kept |
| `rootproof case new` | Create a case for a complaint and print its ID | Kept |
| `rootproof scenario set --flag <id> --stop worker` or `scenario clear` | Choose which planted bugs new cases have in their test runs, and whether the orders worker is down in them. Give either or both | Kept |
| `rootproof case stop <id>` or `--all` | Stop cases: no tool works on a stopped case | Kept |
| `rootproof reset` | Put the shop's data back to the start | **Erases shop data** |
| `rootproof fingerprint` | Print a digest of each part that a reset puts back | Kept |
| `rootproof journey <name>` | Run one journey, or `all`, resetting first | **Erases shop data** |

`rootproof migrate` reads `ROOTPROOF_DATABASE_ADMIN_URL` and `ROOTPROOF_APP_PASSWORD` from the
environment.

The journeys are `sign_up`, `search`, `add_to_cart`, `checkout` and `order_history`.
`uv run rootproof journey --help` lists the options. Each run has [a browser of its
own](#the-browser-in-a-test-run).

## Documentation

- [Spec](docs/spec.md): what Rootproof is meant to become, version by version.
- [v1 design](docs/design/v1.md): how the first version is built.
- [ShopLab](docs/shoplab.md): the demo shop as it is today.
- [Decisions](docs/decisions.md): what was settled along the way.

## Licence

[MIT](LICENSE)
