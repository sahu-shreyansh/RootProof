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
