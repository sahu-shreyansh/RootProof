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
| 2026-12-29 | The server sets findings. Cause verified needs reproduced in the same environment with the same saved test, failing with the cause on, passing with it off and failing with it back on. Likely cause needs supporting evidence and alternatives, whose presence the server checks and whose reasoning it cannot | Outcomes come from evidence, not from how sure the agent sounds. |
| 2026-12-29 | The outcome label is the strongest finding, always shown with its environment | One label per case, without hiding that production may be unverified. |
| 2026-12-29 | Low-level `browser_*` tools replace the spec's `browser.explore` | Rootproof makes no model calls, so it can't explore by itself. |
| 2026-12-29 | MCP tool names use underscores (`case_create`), and tables are plural (`cases`) | The Claude API does not allow dots in tool names, and `case` is reserved in SQL. |
