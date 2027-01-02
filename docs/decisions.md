# Decisions

One line each, newest last.

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-29 | Use the `pgsty/minio` image instead of `minio/minio` | MinIO stopped publishing images in October 2025 and archived its repo in 2026. This is a maintained community fork under the same AGPL licence. Nothing uses MinIO until week 3, so it is easy to change. |
| 2026-12-29 | The request ID and the trace ID are separate values | The spec says both "is also the trace ID" and "keep a mapping instead of assuming they are equal". We follow the second. The API creates `req_…` and puts it on every span and log line, so Tempo can find the trace from it. |
| 2026-12-29 | Bug flags have opaque IDs (`B001`) and stay out of telemetry | A flag name such as "payment timeout" in a trace or in code would hand the investigating agent the answer. |
| 2026-12-29 | A flag can't be switched on until its bug exists | Otherwise the switch would look as if it worked while changing nothing. |
| 2026-12-29 | If the flag service can't be reached, the request fails | Treating a flag as off when it is on would silently spoil a benchmark run. |
| 2026-12-29 | The orders worker is RQ's `SimpleWorker`, with no fork per job | Telemetry keeps exporting between jobs, and the memory-leak bug planned for v3 needs a long-lived process. |
| 2026-12-29 | `docs/spec.md` leaves out the pitch, job-search and personal-plan parts of the original | This repo is public. |
| 2026-12-29 | `main` requires a pull request and all three CI checks, for admins too, with no force pushes and no reviewer approval | A failing check must block a merge, and there is one developer, so nobody else can approve. |
| 2026-12-29 | The frontend uses Node 24 and TypeScript 6.0 | Node 20 is past its end of life, and Next.js's lint rules don't support TypeScript 7 yet. |
| 2026-12-29 | The shop's own browser tests live in `shoplab/frontend/e2e/` and run in Playwright's Docker image | `journeys/` is for the scripts Rootproof replays. The image brings its own browsers, so nothing needs installing with sudo. |
| 2026-12-29 | `cause_verify` replaces the spec's `flag.toggle`. The agent names a file and function, or a service, and never sees a switch. v1 uses ShopLab's switches; testing a candidate fix comes later | A list of flags would name the bugs, and real apps have no switches. |
| 2026-12-29 | A verification attempt needs a hypothesis with supporting evidence, and each case has 3 | Attempts must not be guesses that search for the answer. |
| 2026-12-29 | "No switch there" means could not test. It never rules a cause out | A missing switch is no evidence about the cause. |
| 2026-12-29 | Benchmark runs use a generated copy of the code, with flag branches stripped and a short neutral git history. It is built before the week 4 benchmark; runs on the full repo before then are development only and never count as results | The flag branches, tests, spec and history give the answers away, and `repo_locate` still needs a last commit. |
| 2026-12-29 | A flag has one place: a plain `if`/`else` with the whole buggy path on one side and the whole correct path on the other | A script must be able to strip it. |
| 2026-12-29 | Code is referred to by file and function, never line number, and flag checks must not reach logs or spans through tracebacks or errors | The copy's lines differ from the running code, and tracebacks print source. |
| 2026-12-29 | The server sets findings. Cause verified needs reproduced in the same environment with the same saved test, failing with the cause on, passing with it off and failing with it back on. Likely cause needs alternatives, and trace, log or test-run evidence from a reproduced run or the reporter's confirmed request; code alone is not enough. The server checks that these are there, not that the reasoning is right | Outcomes come from evidence, not from how sure the agent sounds. |
| 2026-12-29 | The outcome label is the strongest finding, always shown with its environment | One label per case, without hiding that production may be unverified. |
| 2026-12-29 | Low-level `browser_*` tools replace the spec's `browser.explore` | Rootproof makes no model calls, so it can't explore by itself. |
| 2026-12-29 | MCP tool names use underscores (`case_create`), and tables are plural (`cases`) | The Claude API does not allow dots in tool names, and `case` is reserved in SQL. |
| 2026-12-29 | The agent can withdraw a hypothesis with a reason, and a withdrawn one never counts. Only `cause_verify` rules one out | An agent that disproves its own idea must not end at likely cause. |
| 2026-12-29 | A scenario (flags on, services stopped) is set outside the agent. Every test run starts from a reset that restores the data and reapplies it | The spec's reset would otherwise switch off the bug being investigated. |
| 2026-12-29 | `cause_verify` starts from the scenario as it is, returns ruled out if the suspect's cause is already off and the test fails, and never switches a cause on | Switching on a cause that was not there would manufacture the failure. |
| 2026-12-29 | Assertions are `order_status`, `order_created`, `element_enabled` and `amount_equals`, with no text match | V1-7 forbids matching a generic message. |
| 2026-12-29 | A case's reporter is set by the `rootproof case new` command, not by a tool | Text in a complaint must not be able to choose whose data the agent reads. |
| 2026-12-29 | Frontend flags are read in the Next.js server component, which passes a neutrally named setting; the page renders per request | The browser must never see a flag. |
| 2026-12-29 | Time waiting for a person or for another run's turn does not count towards a case's 10 minutes | The budget measures investigating, not queueing. |
| 2026-12-29 | Fix pull requests (V1-18) are in week 4, with their own short design, and re-run the reproduction with `candidate_fix` | The week 4 plan includes them. The spec's scope table still says fix PRs are not in v1. |
| 2026-12-29 | From week 3, duplicate complaints are linked when the error signature from their confirmed requests, the release and the environment match. A request with no error is never linked | A healthy-looking request would merge unrelated bugs. |
| 2026-12-29 | Personal data is masked at capture through `data-private` marks, Playwright traces are not stored, and `case_create` takes no screenshot | A picture or trace can't be cleaned reliably afterwards, and a pasted image reaches the model before Rootproof sees it. |
| 2026-12-29 | ShopLab stands in for production by running the reporter's journey with `ENVIRONMENT=production` before the case, then restarting as staging and resetting | v1 must show a production cause left unverified, and a second stack is heavy for an 8 GB machine. |
| 2026-12-29 | A bug file lists its switch targets, both the page component and the function using the setting for a frontend bug. The list is fixed before any agent investigates that bug | An agent will likely suspect the component that uses the setting, and targets added afterwards would fit the benchmark to its answers. |
| 2026-12-29 | The scenario is set for the whole environment and copied into each new case | Cases made by `case_create` need one too, or a reset would switch off their bug. |
| 2026-12-29 | A screenshot a person uploads is refused unless they confirm it is masked | Masking text inside a picture would add a tool and still miss things. |
| 2026-12-29 | Duplicates are linked automatically, with undo, only within one tenant. Each benchmark case runs in its own tenant | Complaints about the same bug must be investigated separately in the benchmark. |
| 2026-12-29 | Emails and phone numbers are masked by pattern. Names and addresses are masked only where they match the reporter's or test account's own record | A pattern can't reliably find names and addresses, so other people's stay in the text. |
| 2026-12-29 | Every traceback leaving a service, to logs, spans or stdout, is rewritten to file and function, and a failed flag read raises one neutral error | A source line or a flag's URL would hand the investigating agent the answer. |
| 2026-12-29 | A failed database call raises `DatabaseError` with no message from the database, database spans keep SQL only up to its first quote, and PostgreSQL logs with `log_min_messages=log` | Error messages and SQL text quote values, so a customer's name would reach logs and traces. |
| 2026-12-29 | Ruff's ternary rule (SIM108) is off | Flag branches must be a plain `if`/`else`. |
| 2026-12-29 | Reset and the run lock are endpoints of ShopLab's flag service, called only by Rootproof's server side | It is already hidden from the agent and sends no telemetry, and `docker compose exec` would not work from an isolated worker. |
| 2026-12-29 | The orders worker has its own heartbeat | RQ's stops while a job runs in the worker process, so a dead worker's job looked like a running one for minutes. |
| 2026-12-29 | Seed accounts have a fixed password salt and creation time | So that two seeded databases are identical. They are public test accounts. |
| 2026-12-30 | Rootproof's Python code is one package, `rootproof/`, and the dashboard sits outside it in `dashboard/` | Top-level names such as `apps` or `connectors` in the wheel could clash with a user's own code. |
| 2026-12-30 | Journeys are Python, driving a Playwright server in Docker | The server that runs them is Python, and nothing has to be installed on the host. |
| 2026-12-30 | A reset also sets the payment outcome | It keeps one server-side way of setting up a run, so the browser never talks to the payment provider's settings. |
| 2026-12-30 | The journeys keep their own list of accounts and products, checked against the seed by a test | The `rootproof` wheel must not import the demo shop. |
| 2026-12-30 | A refused or unanswered order with no order made is `fail` for `order_created`; a 401 or an empty cart is `error` | Valid details were submitted, so a refusal is what the customer saw. Those two are the script's fault. |
| 2026-12-30 | `rootproof journey` takes an assertion as JSON, but no flags | A scenario holds the answer. Setting one by hand is the later `rootproof scenario` command. |
| 2026-12-30 | The flag service writes no access log | Each flag read printed the flag's ID to the container's log. |
| 2026-12-30 | v1 is multi-agent: a lead investigator, evidence agent, reproducer and skeptic inside the user's Claude Code or Codex, with one agent doing every job where subagents aren't available. Week 3 builds them; week 4 compares one against four. | Separate jobs, and a claim checked by an agent that did not make it, may be more accurate. The benchmark decides whether it is. |
| 2026-12-30 | All agents share one case, session and budget. The server enforces every rule on every call, and the agent's role is recorded but never used for access control. | The role is self-reported, and Codex can't restrict tools per subagent. |
| 2026-12-30 | The skeptic gets the claim, the complaint text and the evidence IDs, not the lead's reasoning, and has no `case_get`. It can't verify or rule out a cause. | It should not be led to the lead's conclusion, and only a test with the cause switched proves anything. |
| 2026-12-30 | A case that names a cause needs a challenge to it and every challenge answered; changing the statement or suspect needs a new one. A case with no named cause needs none. A spent budget with that unfinished ends without a named cause. | A cause nobody has challenged is not reported as one. |
| 2026-12-30 | The challenge tools and that rule are built in week 2 with the MCP server, and apply to one agent too. | The server's rules don't depend on how many agents there are. |
| 2026-12-30 | Rootproof has its own PostgreSQL server, on port 5433. | ShopLab's database user is that server's superuser, so a second database on it would be readable to the shop. |
| 2026-12-30 | Migrations are numbered SQL files applied by `rootproof migrate`, which `make up` runs in a one-off container once the stack is up. | A small runner does what is needed without adding a migration library. |
| 2026-12-30 | Rootproof runs as a database user that deletes nothing and can't select `cases.scenario`. | The database then holds these rules even if the code has a mistake. |
| 2026-12-30 | The environment's scenario is in `environment_scenarios`. The normal user writes it but can't read it, and only the database copies it into a case. | No code path can put a chosen scenario on a case, or read one back by accident. |
| 2026-12-30 | A request's trace ID may start empty and is filled in once. | A run has its request IDs before the trace is stored. |
| 2026-12-30 | The MCP server uses the official `mcp` SDK's low-level server, over stdio only. | One handler for every call, so no tool can go round the gate. |
| 2026-12-30 | The tenant is `ROOTPROOF_TENANT`, `local` by default. `rootproof mcp` and `rootproof case` log in as `rootproof_app` and nothing else. | The database's rules hold only for that user. |
| 2026-12-30 | A case keeps the limits it was first bound with. Binding is not counted. | Reconnecting must not give a case more budget. |
| 2026-12-30 | Personal data is masked in the store as it writes, and again in what the gate returns. Names are matched whole and by each part. | No handler can store or return text unmasked. |
| 2026-12-30 | A call the budget let in finishes even if another call has since moved the case to `reporting`. | Otherwise a refused call would throw away work already paid for. |
| 2026-12-30 | An error the design has no code for is `internal`, and its message is only the error's type. | The error's text can quote a name or an address. |
| 2026-12-30 | `case_create` and `case_open` are refused with `out_of_scope` in a session bound to another case. | A session never moves to a second case. |
| 2026-12-30 | One `journey_run` takes one browser step. With none left the run is `budget_exhausted`, and the case carries on otherwise. | A run is the unit the agent chooses, and the other tools are still useful. |
| 2026-12-30 | A run that never started returns `error` with no test or run ID, and keeps no evidence. | There is no app version or environment to record it with. |
| 2026-12-30 | When the environment can't be set up, the agent is told only that. The environment's own message is dropped. | It can name a flag or a service from the scenario. |
| 2026-12-30 | A stopped case's run ends at the next journey step or wait, and keeps no evidence. | The kill switch stops work, and a half-run proves nothing. |
| 2026-12-30 | The browser server is part of the stack, on a network of its own. | `journey_run` needs it at any time, and it must not reach the flag service by name. |
| 2026-12-31 | The journey says which status an order should reach, from the payment outcome, and `within_s` is 30 to 120. | An agent could otherwise make a healthy shop look broken. |
| 2026-12-31 | A request any test run made is never the reporter's. A run's requests are saved with its ID, or as `discarded`. | Test runs sign in as the accounts that complain, so a passing run could support a cause. |
| 2026-12-31 | A request is confirmed by looking up its ID. One only found in a time window is evidence that does not qualify. | The design says qualifying evidence comes from a confirmed request. |
| 2026-12-31 | Another customer's ID and a missing one get the same `not_found`, after the same 10 s wait. | The answer and its timing must confirm nothing. |
| 2026-12-31 | Tempo or Loki not answering is the error `unavailable`. | An empty result would read as nothing happened. |
| 2026-12-31 | `repo_locate` shows an include list of source folders and no commit messages. | A new file is hidden until listed, and this repository's history names the bugs. |
| 2026-12-31 | `contains` is matched by the server on masked text, and never put in a query. | Matching the raw text would let an agent test for a name or address. |
| 2026-12-31 | A verification's runs don't count towards the case's 10 minutes, and take no browser steps. | Three runs could spend the budget, and then the verified cause could not be challenged or named. |
| 2026-12-31 | "Supporting evidence" for `cause_verify` means a record in the hypothesis's `evidence_ids`. | The design does not say what else would count. |
| 2026-12-31 | A call to `cause_verify` refused as invalid uses no tool call either; a busy or silent environment is `unavailable` and uses no attempt. | Nothing was tried. |
| 2026-12-31 | Where nothing switches the suspect, `cause_verify` makes no run and answers `could_not_test`. | Runs could decide nothing. |
| 2026-12-31 | One verification at a time and a dead server's case are told by PostgreSQL advisory locks. | The database lets them go when the server dies, with no timeout to guess. |
| 2026-12-31 | A verified finding is kept on its hypothesis, in `verification`. | Findings are worked out again at every change and need something to work from. |
| 2027-01-01 | Reopening a case left in `verifying` does not reset the shop; the next run's reset does. | A dead server's run lock outlasts an early reopen, so that reset waited and restored nothing. |
| 2027-01-01 | A finished report is saved in a new table, `reports`, that the normal user can't change. | The design returns a `report_id` but names no table, and a report must stay as the reviewer sees it. |
| 2027-01-01 | `case_finish` also returns the environment, and a person reads the report with `rootproof report`. | An outcome is always shown with its environment, and nothing else could show the report yet. |
| 2027-01-01 | A finished case refuses every write, including from calls that were already running. | The report would no longer match the case. |
| 2027-01-01 | With equal findings the outcome names staging; with insufficient evidence, the environment tests ran in, or none. | The design does not say. |
| 2027-01-01 | A report says several agents took part when a call reported `evidence`, `reproducer` or `skeptic`. | A lead that falls back to doing every job reports `single` and is one agent. |
| 2027-01-02 | Each browser run has two containers and an isolated network of its own, which replace the browser service in the stack. Docker 28.0 is needed. | The browser service reached every port on the host's localhost, the flag service included. |
| 2027-01-02 | A relay beside the browser is its only way out, to the shop's pages; the API is reached only as the frontend passes it on. | It keeps the shop as a customer sees it, and gives the browser one address. |
| 2027-01-02 | The server starts containers with the `docker` command, as the user who runs it. | It needs nothing more installed. That user can already use Docker, which is as good as root. |
| 2027-01-02 | Leftover containers and networks are removed by a later run, once older than the 10 minutes a run's containers can live, by Docker's clock. | A live run is never touched, even when this machine's clock is wrong. |
| 2027-01-02 | A scenario's stopped service is a mark in Redis that lives as long as the run lock, and a keeper in the service's container acts on it. Rootproof does not stop the container. | A server that is killed can't start a container again, and the lock already runs out by itself. |
| 2027-01-02 | Jobs queued while a service was stopped are dropped when it returns. | Done late, they would show in the run's trace, and a worker that is down never does them. |
| 2027-01-02 | The stopped worker has a bug file of its own, `S001`, whose targets are the names the service goes by: in the stack, in its telemetry and in the documents. | The design lists targets for flags only. An agent knows a service by any of those names. |
| 2027-01-02 | The lead passes the skill's version and its model when it opens a case. The server reads the host from the connection. | The host names itself to the server, but nothing tells a server which skill or model is calling. |
| 2027-01-02 | The skill turns off shell, file and web tools in the user's session while it works. | The lead reads text that customers wrote, and a repository on the same machine could hold the answer. |
| 2027-01-02 | The plugin runs the server from the repository it is in. | Installing it from anywhere else is the packaging work of week 5. |
| 2027-01-02 | Each run of `scripts/agent_runs.py` has a tenant of its own, an empty folder and no servers but Rootproof's. | So that no run sees another's data, the answers, or the accounts connected to the user's Claude. |
