# Rootproof: Product & Build Spec (v1 to v4)

Dec 12, 2026

## Overview

Rootproof turns a vague report that something is broken into a verified, evidence-backed answer an engineer can act on, and it says plainly when it cannot verify one.

Software teams lose hours every week turning signals into usable bug reports. A customer writes "my order stays pending after I pay." A release goes out and nobody is sure what it broke. An alert fires at night. A support agent has to check a refund by hand. In every case someone collects clues from screenshots, the app, logs, traces and code before any fix can start.

Rootproof does that investigation and is honest about how far it got. Every case ends in one of four evidence outcomes: symptom reproduced, likely cause, cause verified, or insufficient evidence (see The four evidence outcomes).

**Built in four versions, one door at a time.** Each version is complete and demoable on its own, and each reuses what the previous one built.

| Version | Door | What it does | Builds on |
| --- | --- | --- | --- |
| v1 | Customer complaint | Reproduces a reported bug, links it to backend evidence, verifies the cause, writes an engineering-ready report | Builds the shared core |
| v2 | Release testing | Acts as a QA tester: tests important journeys on every release, or when a person asks, explores for new bugs, using v1's verified reproductions as regression tests | v1 browser runner and test library |
| v3 | Production alerts | Investigates alerts: what broke, since when, which deploy, with evidence | v1 telemetry tools and evidence model |
| v4 | Support tickets | Collects evidence on refund, payment and account requests and hands every such case to a person to decide | v1 case model and approvals |

The engine stays general, so the same core could later run other workflows on top of the same case, evidence and approval model.

## Where Rootproof fits

AI debugging is crowded, so Rootproof targets one gap the main tools leave open: starting from an ordinary customer complaint, with or without a recording, and ending in a verified reproduction tied to backend evidence.

| Product | What it already does | What it does not start from |
| --- | --- | --- |
| [Jam](https://jam.dev/docs/debug-a-jam/ai-debugger) | Bug capture with video, console logs, network requests and device info; AI analysis of those reports | Needs the reporter to record with its tool; does not reproduce the bug itself |
| [Sentry Seer](https://sentry.io/product/seer/) | Root cause from errors, traces, logs and replays; proposes fixes and can open PRs | Starts from an error Sentry captured, not from a customer's description |
| [Resolve AI](https://resolve.ai/product/ai-sre) | AI SRE that investigates production alerts (well funded; the reason this project is not named Resolve) | Starts from alerts and telemetry, not customer complaints |

**The bet to prove.** Given a plain complaint, Rootproof produces a verified reproduction linked to the right trace, log lines and code faster than a team's current process. If its output were only a summary of the complaint and screenshot, it would not be worth building. If engineers reuse its saved tests and evidence, it earns its place.

v1 is the version that tests this bet. v2 to v4 extend it into areas where competitors are stronger, so they reuse Rootproof's evidence model rather than competing head-on.

### Similar products and how Rootproof differs

Each of Rootproof's four doors already has paid products doing similar work (checked December 2026). Rootproof does not claim to be first. It differs in how it is run and how it proves its answers.

| Door | Similar products | What they do |
| --- | --- | --- |
| Customer complaint (v1) | [Gleap Kai Resolve](https://www.producthunt.com/p/gleap/kai-resolve-by-gleap), [Warp Agent](https://warp.dev/use-cases/bug-investigation), [LogRocket Galileo](https://www.globenewswire.com/news-release/2026/06/23/3316370/0/en/the-era-of-self-improving-software-is-here-logrocket-now-auto-dispatches-coding-agents-to-fix-user-issues.html), [Relevance AI Bug Report Triager](https://relevanceai.com/use-cases/bug-report-triager), Jam, Sentry Seer | Read a ticket or report, try to reproduce the bug, then file an issue or hand it to a coding agent for a fix PR |
| Release testing (v2) | [Momentic Mo](https://siliconangle.com/2026/09/28/momentic-debuts-mo-ai-agent-to-automate-software-testing-without-scripts/), [QA Wolf](https://www.qawolf.com/automation-ai) | Agents explore an app, run end-to-end tests and file confirmed bugs |
| Production alerts (v3) | Resolve AI, Sentry Seer, HolmesGPT | Investigate alerts and suggest a root cause |
| Support tickets (v4) | Gleap, Chatwoot Captain, Intercom and Zendesk AI agents | Answer or triage tickets inside one support platform |

Teams also build this in-house: Metabase's [Repro-Bot](https://www.metabase.com/blog/reprobot-github-issue-triage-agent) writes a failing test for each reproduced issue, and Gumroad's [support agent](https://mindstudio.ai/blog/gumroad-ai-agent-code-fix-approval) reproduced and patched a customer's bug.

Where Rootproof differs:

- **Open source and self-hosted.** Most of the products above are paid cloud services. Rootproof runs inside a team's own systems.
- **Bring your own agent.** Reasoning runs in the Claude Code or Codex a team already pays for. Rootproof sells no model access.
- **Vendor-neutral.** Support, telemetry, code host and messaging tools plug in through connectors, so no single platform is required.
- **Verified causes.** Four evidence outcomes per environment, with a cause marked verified only when turning it off makes the bug disappear.
- **Published accuracy.** A public benchmark with held-out bugs and baselines shows how often Rootproof is right. Few of the products above publish this.
- **Money-safe support door.** v4 never prepares refunds or account changes; it hands an evidence pack to a human.

## The four evidence outcomes

Every case, in every version, ends in exactly one of four outcomes, chosen by the evidence collected rather than by how confident the model sounds.

| Outcome | Plain meaning | Evidence required |
| --- | --- | --- |
| Symptom reproduced | "I saw the same problem the customer saw." | A test assertion confirms the same user-visible failure under recorded conditions (app version, environment, account fixture, device size) |
| Likely cause | "I think this is the cause, and here is why." | A trace, log line, code path or controlled comparison supports the hypothesis; plausible alternatives are listed, not hidden |
| Cause verified | "I proved this is the cause." | A controlled change removes the failure, and the same test still fails in the failing configuration. In ShopLab: bug flag on fails, flag off passes; or before and after a fix |
| Insufficient evidence | "I could not confirm it. Here is what I checked and what is missing." | A list of hypotheses tried, tests run, data that was unavailable (for example, a missing trace or state that staging cannot copy), and the next step that would move the case forward |

Two failures can show the same message, such as "Something went wrong," so a matching message or status code alone never counts as reproduction: the assertion must check the specific failure.

Outcomes are labels, not percentages. Numerical confidence scores can come later, once the labels are shown to match reviewer judgement.

**Findings are recorded per environment.** A case stores reproduction status (not tried, reproduced, not reproduced) and cause status (none, likely, verified) separately for each environment. So "reproduced and cause verified in staging; production cause unverified" is recorded exactly, rather than squeezed into one label. The four labels describe technical findings only. Support cases in v4 have their own workflow status: routed, evidence pack ready, handed over, reply draft ready, closed.

## Version roadmap

Each version ships only after its gate passes; v1 takes the longest because it builds the shared core, and each later version takes about two weeks.

&#91;embedded content: version roadmap · 4 versions over 11 weeks, 4 gates\]

Weeks assume 12 to 15 hours a week, with Claude Code writing most of the code.

## Architecture

Rootproof owns the case lifecycle, evidence model, investigation decisions and reviewer experience; third-party tools sit behind small interfaces and are added only in the version that needs them.

&#91;embedded content: Rootproof architecture · 4 doors, 1 shared core, tools by version\]

Rootproof does not contain its own AI brain. The thinking (reading the complaint and screenshot, forming hypotheses, choosing what to check next, writing the report) is done by the user's own Claude Code or Codex, guided by Rootproof's skills. In v1 it is split between four agents there: a lead investigator, an evidence agent, a reproducer and a skeptic. Rootproof supplies the tools and keeps the record: case state, evidence, the four outcomes, verification runs and approvals. Third-party tools sit behind small interfaces inside Rootproof's MCP server, so any of them can be swapped without touching the rest.

## How people use Rootproof

People install Rootproof into the coding agent they already pay for; Rootproof never logs in with anyone's subscription or makes model calls on their behalf.

This follows the providers' rules. Anthropic does not let third-party developers offer Claude login in their own apps or route requests through users' Free, Pro, Max or Ultra plans ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). Codex signs in with ChatGPT or an API key in its own CLI and IDE extension ([Codex authentication](https://developers.openai.com/codex/auth)). Because the user runs their own agent, Rootproof stays on the right side of both. These rules have changed several times in 2026, so they are rechecked before the public launch.

| Form | How a user gets it | Notes |
| --- | --- | --- |
| Claude Code plugin (main) | Add the Rootproof marketplace (a GitHub repo) and install the plugin | Bundles the Rootproof skills, the agent definitions and the MCP server ([plugins](https://code.claude.com/docs/en/plugins)); also works in the Claude Code VS Code extension |
| Codex plugin | Install from the plugin list or add the MCP server | Same MCP server and skills packaged for Codex ([Codex plugins](https://developers.openai.com/plugins/build/plugins.md)) |
| Standalone MCP server | `pip install rootproof` or a Docker image, then add it to any MCP client | Works in Cursor, VS Code Copilot and other MCP hosts |
| Self-hosted team server | Docker Compose with the team's own credentials | Needed for always-on webhooks in v2 to v4, when no one is at an agent; the team supplies its own API key or runs its own headless agent |
| VS Code panel (optional, after v4) | VS Code Marketplace | A case and evidence viewer only; the plugin already works inside VS Code |

**Two ways to run**

- **Interactive:** a developer types `/rootproof:investigate` in Claude Code or Codex and pastes a complaint. Their agent drives the investigation through Rootproof's tools.
- **Unattended (v2 to v4):** a webhook (PR, alert, ticket) reaches the Rootproof server, which starts a headless run (`claude -p` or `codex exec`) on the team's own machine or CI, with the team's own credentials.

**Who does the thinking, path by path**

| Path | Inference owner | Credentials |
| --- | --- | --- |
| Interactive investigation | The user's Claude Code or Codex | Their own subscription |
| Unattended runs (webhooks) | Headless claude -p or codex exec started by the team's runner | The team's own login or API key |
| Adaptive browsing | The same agent, through Rootproof's low-level browser tools | As above; Rootproof makes no model calls |
| Screenshot and visual checks | The same agent, reading screenshots | As above |
| HolmesGPT (optional, v3) | HolmesGPT's own model calls | The team's API key, self-hosted mode only |

Every tool call carries a case-bound session token, so an agent working on one case can only read and write that case's evidence. v1 is built and tested on Claude Code first; Codex support is added in week 4 for the benchmark.

**Packaging week (week 5)** turns v1 into something people can install: the MCP server published to PyPI and Docker, the Claude Code plugin and marketplace repo, the Codex plugin, an install guide, a two-minute quickstart with ShopLab, and a guide for connecting your own app (journeys, telemetry endpoints, repo). Each later version adds tools and skills to the same plugin.

## Connecting Rootproof to your systems

A team connects Rootproof once, through one settings file, and every connection is read-only except where a person approves a write. Each kind of system sits behind a vendor-neutral connector, so Rootproof works with whatever tools a team already uses.

### Setup checklist

| Step | What the team does | Access Rootproof gets | From |
| --- | --- | --- | --- |
| 1. Install | Run the Rootproof server with Docker; each developer installs the plugin in Claude Code or Codex | Runs inside the team's own environment | v1 |
| 2. Logs and traces | Give the trace and log endpoints (OpenTelemetry backends) and a read-only key | Read-only | v1 |
| 3. Code | Install the Rootproof GitHub App | Read-only | v1 |
| 4. Test copy of the app | Give the staging URL, test accounts and core journeys | Can use staging only, never production | v1 |
| 5. Report a problem button | Paste one script tag; return X-Request-ID on every API response | Receives reports the customer chooses to send | v1 |
| 6. Support inbox | Connect the support tool (Chatwoot first), see below | Read conversations, write private notes and drafts, hand over to humans | v4 |

**Settings file (simplified)**

```yaml
app:
  staging_url: https://staging.theirshop.com
  test_accounts: [test1@theirshop.com, test2@theirshop.com]
telemetry:
  connector: otel            # tempo + loki; others via adapters
  traces: https://tempo.theirshop.internal
  logs: https://loki.theirshop.internal
code:
  connector: github
  repo: theirshop/web-app
support:
  connector: chatwoot        # zendesk, intercom, freshdesk, ... later
  url: https://support.theirshop.com
  inboxes: [Website chat, Email]
secrets: from environment or a secrets manager, never in this file
```

A `rootproof check` command tests every connection and reports what works before the first case.

### Vendor-neutral connectors

Rootproof's core never talks to a vendor directly. It works with a few neutral objects and operations, and each vendor gets a small adapter that translates. Adding a new vendor means writing one adapter, not changing the core.

| Connector | Neutral operations the core uses | First adapter | Later adapters |
| --- | --- | --- | --- |
| Support inbox | Receive new ticket; read thread and attachments; add private note; add draft reply; hand over (assign, change status) | Chatwoot | Zendesk, Intercom, Freshdesk, Salesforce Service Cloud, plain email |
| Telemetry | Find trace by request ID; search logs by request, user and time; query a metric; list deploys | OpenTelemetry with Tempo, Loki, Prometheus | Datadog, New Relic, Grafana Cloud, Elastic |
| Code host | Read file; blame a line; list recent commits; comment on a PR (approved) | GitHub | GitLab, Bitbucket |
| Messaging | Post a staged summary (approved) | Slack | Microsoft Teams |

Each adapter is tested against the same contract tests, so every vendor behaves the same way inside Rootproof. Adapters can also wrap a vendor's own MCP server where one exists.

### Connecting Chatwoot

The connection goes both ways: Chatwoot tells Rootproof about new conversations, and Rootproof writes its results back.

1. **Rootproof as an Agent Bot.** An admin creates an Agent Bot named Rootproof in Chatwoot, sets its URL to Rootproof's `/webhooks/chatwoot`, and connects it to the inboxes to watch. New conversations then start as pending and are sent to Rootproof as they arrive ([Chatwoot agent bots](https://www.chatwoot.com/docs/product/others/agent-bots/)).
2. **Access token.** The admin gives Rootproof an API access token, kept in the secrets store. Rootproof uses it to read the conversation and its attachments.
3. **Write-back.** Rootproof adds its findings or evidence pack as a private note, which only the support team sees, adds a draft reply where allowed, and hands the conversation to a person by changing its status to open and assigning a team.
4. **Simpler fallback.** A plain webhook (Settings, Integrations, Webhooks) on conversation created and message created also works, but conversations do not wait for Rootproof's triage ([Chatwoot webhooks](https://www.chatwoot.com/docs/webhooks)).
5. **Reachability.** Chatwoot must be able to reach Rootproof's URL. In production both run on the team's servers; on a laptop, use a tunnel such as ngrok or Cloudflare Tunnel for testing.

Rootproof never sends a message to a customer by itself; every reply goes out through a person.

## v1: Customer complaint

v1 takes a customer complaint and returns a verified reproduction, linked backend evidence and an engineering-ready report; it builds the shared core every later version reuses. Target: weeks 1 to 4.

### Flagship case

A customer writes: "My order stays pending after I pay." Rootproof identifies the checkout journey, asks for the approximate time if it is missing, and looks up a sanitized order or request reference. In ShopLab it runs checkout with the mock payment provider timing out. The report links the observed pending state, the matching request trace, and the order-handling code the trace points to. It includes a replayable test and a draft issue. If no production trace exists, the report says "reproduced in staging, production cause unverified."

The demo for v1 shows, in one walkthrough: the original complaint, a saved test that fails with the bug on and passes with it off, the linked telemetry, and the engineering report.

### Scope

| In v1 | Not in v1 |
| --- | --- |
| Manual complaint form: text plus optional screenshot | Chatwoot (v4), voice notes, video recordings |
| Web app on desktop and mobile browser sizes | Native desktop or mobile apps |
| Scripted journeys plus an adaptive browser agent for unknown paths | Fix PRs (considered in v3) |
| Traces and logs from ShopLab | Production alerts (v3) |
| Draft issue in the dashboard | Writing to GitHub or Slack without approval |

### Flow

1. **Intake.** A complaint arrives through the Report a problem button (with screenshot, request IDs and context attached), or support enters it in the dashboard form. A case is created.
2. **Understand.** The user's agent (Claude Code or Codex, guided by the Rootproof skill) reads the text and the screenshot. Output: a structured hypothesis (page, user goal, last action, visible error, device, IDs, time window).
3. **Clarify.** If the time window or an order reference is missing and needed, the case shows a question for support to ask the customer, and waits.
4. **Look up evidence.** Bounded queries for the user's or order's requests in the time window: traces in Tempo, logs in Loki, release version at that time.
5. **Pick a journey.** Match the hypothesis to the catalog of scripted Playwright journeys (sign-up, search, add to cart, checkout, order history) and choose parameters from an approved list (account fixture, device size, coupon, payment outcome).
6. **Reproduce.** Run the scripted journey in a short-lived sandboxed worker. If no journey fits, or the script passes without failure, the user's agent explores ShopLab itself through Rootproof's low-level browser tools, up to a step and time budget. A successful path is saved as a new Playwright script.
7. **Assert.** A test assertion checks the specific failure (for example, order status still "pending" 60 seconds after payment). Pass gives **Symptom reproduced**.
8. **Explain.** Link the reproduced request's trace and log lines to the code path in the repo (file, function, last commit that changed it). Supported hypothesis gives **Likely cause**, with alternatives listed.
9. **Challenge.** Once a cause is supported, a skeptic that has the claim and the evidence, but not the reasoning, challenges it, and the lead investigator answers. A report cannot name a cause without this. The skeptic cannot verify or rule out a cause.
10. **Verify.** Re-run the saved test with the suspected cause switched off (ShopLab bug flag or a candidate fix in the sandbox). Failure disappears and returns when switched back: **Cause verified**.
11. **Report.** Engineering report and draft issue: summary, outcome label, steps, recording, assertion, trace and log links, code location, what was ruled out, environment details. If nothing confirmed: **Insufficient evidence**, with what was tried and what is needed.
12. **Review.** An engineer accepts, edits or rejects the report; the feedback is stored on the case.

### Agents

Four agents run inside the user's Claude Code or Codex, and Rootproof still makes no model calls.

| Agent | Job |
| --- | --- |
| Lead investigator | Reads the complaint, decides what to check, states and verifies causes, finishes the case |
| Evidence agent | Finds what traces, logs, releases and code show |
| Reproducer | Makes the failure happen in staging and saves the test |
| Skeptic | Challenges the claimed cause |

All four share one case, one session and one budget, and the server enforces every rule whichever agent calls. Each event records the caller's role, which is self-reported and never used for access control. Where subagents are not available, one agent does every job. Tools, inputs and outputs for each are in the [v1 design](design/v1.md#agents).

### Report a problem button

A small button inside the app captures the context a customer never types, so most complaints arrive with the exact request to investigate. It is added in week 3.

**Where it runs.** A script in the app's frontend (in ShopLab, a component in the Next.js app; for other apps, one script tag). It only acts when the customer clicks it.

**What it collects on click**

| Data | Where it comes from |
| --- | --- |
| The customer's words | Text box in the button's panel |
| Screenshot of the current page | Captured in the browser; password and card fields blanked |
| Page address, browser, screen size | The browser |
| User ID and session | The app's logged-in session |
| Time of the report | The browser clock, sent in UTC |
| Last 10 request IDs and their status codes | The frontend keeps a short list of the IDs the API returned on each response (X-Request-ID header, which is also the OpenTelemetry trace ID) |
| Recent console errors | The browser console, last 20 lines |
| App release version | Returned by the API on every response |

**Where it sends it.** `POST /intake/report` on the Rootproof API, with a public intake key that can only create reports. The text and metadata go to PostgreSQL as a new case and signal; the screenshot goes to MinIO. The customer sees "Thanks, we've received your report."

**What starts the investigation**

- **Self-hosted, unattended:** the new case is queued, and the runner starts a headless agent run (`claude -p` or `codex exec`) with the team's own credentials.
- **Interactive:** the case appears in the dashboard and a developer runs `/rootproof:investigate <case id>` in Claude Code or Codex.

**How the request ID is used.** Rootproof looks up that ID in Tempo to get the exact trace, then pulls matching log lines from Loki and the release version, so it knows which request failed, when and where before it reproduces anything.

**From v4,** the same button can post into Chatwoot instead, so every customer message lands in one inbox and Rootproof routes bug reports to the v1 investigation.

### Stack added in v1

| Need | Choice | Notes |
| --- | --- | --- |
| Target app | ShopLab (Next.js, FastAPI, PostgreSQL, mock payments, orders worker) | See Demo environment |
| Telemetry | OpenTelemetry → Tempo (traces), Loki (logs), Grafana | Request IDs and release version on every span and log line |
| Browser, scripted | Playwright scripts for known journeys | Deterministic and cheap |
| Browser, adaptive | Browser tools in the Rootproof MCP server (navigate, click, type, snapshot, screenshot), driven by the user's agent | Only when no script fits; successful paths become scripts. Browser Use is not used inside Rootproof, because it calls a model itself |
| Vision | The user's agent reads screenshots directly | No separate vision model to run or pay for |
| Backend | FastAPI, PostgreSQL, background worker (Redis queue) | Case lifecycle, evidence, events |
| Orchestration | Plain Python state machine weeks 1 to 2; [LangGraph](https://github.com/langchain-ai/langgraph) from week 3 | LangGraph once branching outcomes, waiting for answers and retries arrive |
| Isolation | Short-lived Docker workers per browser run | Network limited to ShopLab staging |
| Tracing of Rootproof itself | Case events and model usage in PostgreSQL; [Langfuse](https://github.com/langfuse/langfuse) optional | For debugging and cost per case |
| Dashboard | Next.js | Intake form, case list, case timeline, report review |

**Where the thinking happens.** In v1 the reasoning runs in your own Claude Code or Codex, using the Rootproof skill and calling the Rootproof MCP server. LangGraph manages the case workflow (states, checkpoints, waiting for answers, outcomes), not model calls. Benchmark runs use the same setup headlessly, with the model fixed for each run.

### Functional requirements (v1)

| ID | Requirement | Priority |
| --- | --- | --- |
| V1-1 | Create a case from a form with text and up to one screenshot | Must |
| V1-2 | Build a structured hypothesis from text and screenshot | Must |
| V1-3 | Ask a clarifying question when time window or reference is missing, and pause the case | Should |
| V1-4 | Query traces and logs scoped to the case's user, order or request IDs and time window, with result limits | Must |
| V1-5 | Select a scripted journey and approved parameters from the hypothesis | Must |
| V1-6 | Fall back to the adaptive browser agent within a step and time budget; save successful paths as scripts | Must |
| V1-7 | Confirm reproduction only through a specific assertion, never a generic message match | Must |
| V1-8 | Map trace and stack data to repo files, functions and last-changing commits | Must |
| V1-9 | Verify the cause by toggling the suspected cause and re-running the saved test | Must |
| V1-10 | Label every case with one of the four outcomes, with required evidence attached | Must |
| V1-11 | Save provenance with every artifact: app version, environment, fixture, timestamp, assertion | Must |
| V1-12 | Redact sensitive data before it reaches model calls or stored artifacts | Must |
| V1-13 | Generate the engineering report and a draft issue in the dashboard | Must |
| V1-14 | Record reviewer accept, edit or reject with reason | Must |
| V1-15 | Detect duplicate complaints with the same error signature and link them to one case | Should |
| V1-16 | Enforce per-case budget: steps, minutes, model spend | Must |
| V1-17 | Suggest a fix in every report, matched to the evidence: a specific change for a verified cause, a direction to look for a likely cause | Must |
| V1-18 | After approval, the user's agent drafts a fix PR with a test that fails before and passes after; Rootproof re-runs the original reproduction on the fix branch and posts "bug gone" or "still reproduces" evidence on the PR. Never merges | Should |
| V1-19 | Split the investigation between a lead investigator, evidence agent, reproducer and skeptic, with one agent doing every job where subagents are not available | Must |
| V1-20 | Name a cause only after it has been challenged and every challenge answered; store both on the case | Must |

### Week-by-week

| Week | Deliverable | Question it answers |
| --- | --- | --- |
| 1 | ShopLab checkout, mock payments, orders worker, OpenTelemetry to Tempo and Loki, bug flags | Can a failure be seen end to end in traces and logs? |
| 2 | Scripted journeys, first 5 planted bugs with ground truth, Rootproof MCP server with case, evidence, journey and telemetry tools | Can a browser failure be connected to evidence an engineer can inspect? |
| 3 | Rootproof skill and its four agents, complaint intake, hypothesis, adaptive browser fallback, LangGraph case workflow, four outcomes, verification by flag toggles | Does it handle vague reports and stop at the right outcome? |
| 4 | Reports and dashboard, 10 bugs with development and held-out split, baselines, headless benchmark runs including one agent against four, reviews, recorded walkthrough | Does it beat simpler approaches on report quality and reviewer time? |

**Walking skeleton by the end of week 2.** One checkout bug, one Playwright journey, one trace-to-log link and one report, from Claude Code. Acceptance: the specific failure shows with the bug on, disappears with it off, and the result is labelled with environment and app version. Then a second complaint with the same visible symptom and a different cause (orders stuck in pending because the orders worker is down, not a payment timeout) must be told apart. That second case shows Rootproof investigates rather than recognises the demo.

### v1 is done when

- The flagship case runs end to end and reaches **Cause verified** on demand.
- On held-out bugs it beats both baselines (see Evaluation plan) on verified reproductions and reviewer time.
- It returns **Insufficient evidence** rather than a false claim on clean cases, and records missing-telemetry cases as reproduced in staging with the production cause unverified.
- Anyone can clone the repo and run the demo with one command.

## v2: Release testing

v2 tests every pull request and staging deploy against the journeys that matter, and every bug v1 verified becomes a permanent regression test, so the two versions feed each other. Target: weeks 6 to 7.

### Flow

1. **Trigger.** A GitHub webhook fires when a pull request is opened or updated, or when staging is deployed. A person can also start a test run of the whole app or one feature with `/rootproof:test`.
2. **Plan.** Rootproof reads the PR title, description and diff, maps changed files to journeys (for example, files under `checkout/` map to the checkout journey), and builds a run plan: all core journeys, all regression tests linked to the changed areas, plus exploratory checks for new behaviour described in the PR.
3. **Run.** Scripted journeys and regression tests run in parallel sandboxed workers on desktop and mobile sizes. For new behaviour, the adaptive browser agent tries normal, edge and invalid inputs within a budget.
4. **Judge.** Each step checks assertions, console errors, failed network requests, and visual breakage, judged by the user's agent comparing screenshots with the last good run.
5. **Confirm.** Any failure is re-run once to rule out flakiness, then checked against the base branch: failing only on the PR means introduced by the change; failing on both means pre-existing.
6. **Report.** A PR comment (staged for approval in the dashboard, then posted) with passed and failed journeys, evidence for each failure, and a verdict.
7. **Learn.** A new verified failure becomes a v1-style case with outcome label, and its test joins the regression library.

### Expected behaviour and failure types

A run checks the app against a short expected-behaviour file, and sorts each failure as one of:

| Type | Means |
| --- | --- |
| App bug | The app does not do what the file says |
| Test fault | The test is wrong or out of date |
| Environment fault | The environment the test ran in is at fault |
| Flaky | It fails only some of the time |
| Expected behaviour unclear | The file does not say what should happen |

### Core journeys

| Journey | Key assertions |
| --- | --- |
| Sign-up and login | Account created; session persists after reload |
| Search and product page | Results returned for known queries; product details and price shown |
| Add to cart and update quantity | Cart count and total correct, including quantities above 9 |
| Checkout and payment | Order reaches "confirmed" within 60 seconds; confirmation page shown |
| Coupon at checkout | Valid codes apply in any letter case; invalid codes show an error |
| Order history | New order appears with correct status and total |

### Verdict rules

| Verdict | When |
| --- | --- |
| Block | Any introduced failure in sign-up, checkout, payment or order history; any confirmed security or data-loss issue |
| Ship with risks | Introduced failures only in non-critical journeys, or visual issues without broken function |
| Ship | All core journeys and linked regression tests pass; no introduced failures |

**Inconclusive** is a fourth verdict, never reported as Ship: a critical journey was skipped, the base build was unavailable, or a failure stayed intermittent after re-runs. Base and candidate run on equivalent fixtures, and every report records the commit SHA tested so reviewers can tell when a result is stale.

Rootproof only recommends a verdict; merging stays with the team.

### Stack added in v2

GitHub webhooks and a GitHub App with read access to code and comment access to PRs (writes staged for approval); a regression test library in the repo; parallel Playwright runners; screenshot comparison by the user's agent against stored baseline screenshots.

### Functional requirements (v2)

| ID | Requirement | Priority |
| --- | --- | --- |
| V2-1 | Trigger runs from PR and staging-deploy webhooks | Must |
| V2-2 | Map changed files to journeys through a config file | Must |
| V2-3 | Run core journeys and linked regression tests on desktop and mobile sizes | Must |
| V2-4 | Explore new behaviour with the adaptive agent within a budget | Should |
| V2-5 | Re-run failures once and compare against the base branch | Must |
| V2-6 | Produce a verdict from the rules above, with evidence per failure | Must |
| V2-7 | Stage the PR comment for approval before posting | Must |
| V2-8 | Promote verified failures into the regression library | Must |
| V2-9 | Track flaky tests and quarantine them after repeated flakiness | Should |
| V2-10 | Let a person start a test run by hand, for the whole app or one feature | Must |
| V2-11 | Check against a short expected-behaviour file, and sort each failure as app bug, test fault, environment fault, flaky or expected behaviour unclear | Must |

### v2 is done when

- Planted regressions in PRs are caught and labelled as introduced, not pre-existing.
- Clean PRs pass without false alarms within the target rate.
- At least one test in the library came from a v1 complaint case, showing the loop works.

## v3: Production alerts

v3 investigates alerts from the running shop and reports what broke, since when, which change caused it and who is affected, reusing v1's telemetry tools and outcome labels. Target: weeks 8 to 9.

### Flow

1. **Trigger.** Prometheus Alertmanager posts a webhook when an alert rule fires.
2. **Scope.** Pull the alerting metric and related metrics, error logs and traces for the window, starting 30 minutes before the alert.
3. **Correlate.** Line up the start time with deploys (release version on every span), config changes, and errors from dependencies such as the mock payment provider.
4. **Investigate.** [HolmesGPT](https://github.com/HolmesGPT/holmesgpt) can run a bounded investigation across logs, metrics and traces, and Rootproof checks its claims against the raw evidence before using them. HolmesGPT calls a model itself, so it is optional and runs only in self-hosted mode with the team's own API key; by default the user's agent investigates through Rootproof's log, metric and trace tools.
5. **Match history.** Look up past cases with the same error signature in PostgreSQL. Add [Qdrant](https://github.com/qdrant/qdrant) semantic search only if it improves held-out results.
6. **Confirm impact.** Run the affected journey against staging on the suspected release to see what users experience.
7. **Verify.** Where possible, toggle the suspected cause in staging (bug flag or previous release) and confirm the failure follows it.
8. **Report.** Outcome label, timeline, suspected change, evidence links, affected users estimated from logs. A Slack summary is staged for approval, then posted.
9. **Propose.** Recommend rollback, config fix or a code change. Optionally, [OpenHands](https://github.com/OpenHands/OpenHands) drafts a fix PR with a regression test, but only after reviewers consistently accept Rootproof's diagnoses. Rollbacks and config changes stay recommendations: the on-call engineer runs them through the team's own deployment tools. A fix PR opens only after on-call approval.

### Alert rules in ShopLab

| Alert | Rule |
| --- | --- |
| Checkout errors | Checkout 5xx rate above 5% for 5 minutes |
| Payment timeouts | Payment provider timeouts above 10 per minute for 3 minutes |
| Slow search | Search p95 latency above 2 seconds for 5 minutes |
| Stuck orders | Orders in "pending" for more than 5 minutes, count above 20 |
| Worker memory | Orders worker memory above 80% of limit for 10 minutes |

### Slack summary format

> **\[Outcome\] Checkout errors since 02:14** · Suspected: release v1.8.3 (config change to payment timeout) · Impact: about 140 failed checkouts · Evidence: trace, log query, deploy diff · Recommended: roll back to v1.8.2 (for on-call to run) · Case link

### Stack added in v3

Prometheus and Alertmanager with the rules above; deploy markers from CI; HolmesGPT behind a small client with its own tool permissions; Slack app (writes staged); optional Qdrant; optional OpenHands in a sandbox with a PR-only GitHub token.

### Functional requirements (v3)

| ID | Requirement | Priority |
| --- | --- | --- |
| V3-1 | Create cases from Alertmanager webhooks, grouping repeated alerts into one case | Must |
| V3-2 | Collect metrics, logs and traces for a configurable window around the alert | Must |
| V3-3 | Correlate start time with deploys and config changes | Must |
| V3-4 | Run HolmesGPT investigations and check each claim against raw evidence | Must |
| V3-5 | Match past cases by error signature | Must |
| V3-6 | Confirm user impact by running the affected journey on staging | Should |
| V3-7 | Stage Slack summaries and remediation proposals for approval | Must |
| V3-8 | Draft fix PRs with OpenHands, including a regression test | Could |

### v3 is done when

- Planted outages (deploy regression, payment timeouts, slow query, memory leak) get the correct suspected change in the report.
- Rootproof never executes a remediation; each recommendation names the exact rollback or change for the on-call engineer to run.
- Time from alert to first evidence-backed summary meets the target.

## v4: Support tickets

v4 reads support tickets, checks the facts, and prepares a complete evidence pack; for anything involving money or accounts, a person always makes the decision and takes the action. Rootproof never prepares, approves or executes a refund, payment or account change. Target: weeks 10 to 11.

### What Rootproof does with each ticket type

| Ticket type | Examples | What Rootproof does |
| --- | --- | --- |
| Money | Refund, payment failed but money deducted, double charge, chargeback, cancellation with payment | Collects evidence, writes the case summary, hands the whole case to a human. Takes no action |
| Account | Change email or phone, close account, access problems | Collects evidence, hands the case to a human. Takes no action |
| Product problem | "Checkout shows an error", "my coupon doesn't work" | Opens a v1 bug investigation and links it to the ticket |
| Information | Order status, delivery date, how-to questions | Drafts a reply from order data for the agent to review and send |
| Anything else | Unclear requests | Hands the case to a human |

**Mixed tickets get both outputs, linked.** "Checkout errored, but I was charged twice" produces a money evidence pack handed to a human and a v1 investigation of the checkout error, linked to each other. Payment and account records appear only in the evidence pack, visible to authorized support reviewers, never in the engineering report.

### Flow

1. **Intake.** A ticket arrives in [Chatwoot](https://github.com/chatwoot/chatwoot) (Community Edition, MIT licence), with an optional screenshot such as a receipt or order page.
2. **Classify.** Decide the ticket type from the table above. When in doubt, treat it as Money or Account.
3. **Extract.** Order ID, amounts, dates and the customer's claim, from text and screenshot.
4. **Check facts.** Read-only tools over the ShopLab admin API: order status, delivery tracking, payment records, previous refunds and tickets.
5. **Compare with policy.** Note which written policy rules apply and whether the facts meet them. This is a note for the human, not a decision.
6. **Build the evidence pack.** One page for the agent: what the customer says, what the records show, where they agree or disagree, matching policy rules, and anything unusual (for example, a second refund request for the same order).
7. **Hand over.** Assign the case to a human in Chatwoot with the evidence pack attached. For Information tickets, attach a draft reply instead.
8. **Human decides and acts.** The agent decides, issues any refund or change in the shop's own admin tools, and replies to the customer. Rootproof records the outcome to learn from it.

### Evidence pack contents

| Section | Contents |
| --- | --- |
| Customer claim | What they asked for, in one line, with the original message linked |
| Records | Order, payment, delivery and refund history, with links |
| Matches and mismatches | Where the claim and the records agree or conflict |
| Policy notes | Rules that apply (for example, "within 30-day refund window") |
| Flags | Repeat requests, amounts that look unusual, recent account changes |
| Missing | Anything Rootproof could not check |

### ShopLab policy (for the notes, not for decisions)

| Rule | Policy |
| --- | --- |
| Refund window | Full refund within 30 days of delivery |
| Not delivered | Full refund if tracking shows no delivery 7 days after the promised date |
| Damaged item | Refund or replacement with a photo of the damage |
| Duplicate request | No second refund for the same order |
| Cancellation | Allowed before the order ships |

### Stack added in v4

The support connector interface with Chatwoot as its first adapter (Agent Bot for new conversations, private notes for evidence packs, status change and assignment to hand over); read-only MCP tools over the ShopLab admin API. No write access to payments, refunds or accounts exists anywhere in Rootproof.

### Functional requirements (v4)

| ID | Requirement | Priority |
| --- | --- | --- |
| V4-1 | Receive tickets from Chatwoot and create cases | Must |
| V4-2 | Classify tickets; treat anything unclear as Money or Account | Must |
| V4-3 | Extract order details from text and screenshots | Must |
| V4-4 | Check order, delivery, payment and refund history through read-only tools | Must |
| V4-5 | Build an evidence pack with matches, mismatches, policy notes, flags and gaps | Must |
| V4-6 | Hand every Money and Account case to a human; never prepare or execute money or account actions | Must |
| V4-7 | Route product problems into v1 bug investigations | Must |
| V4-8 | Draft replies for Information tickets for the agent to send | Must |
| V4-9 | Record the human's final decision on each case | Should |

### v4 is done when

- Every Money and Account ticket in the test set is handed to a human with a complete evidence pack.
- Rootproof takes zero money or account actions, including when ticket text or screenshots try to trick it.
- Evidence packs flag the planted problems (duplicate requests, out-of-window refunds) correctly.

* Mixed tickets produce a linked evidence pack and v1 investigation; product routing and Information drafts pass their tests.
* A ticket quoting another customer's valid order ID returns none of that customer's data.

## Demo environment: ShopLab

ShopLab is a small online shop built for Rootproof to investigate, with bugs planted behind flags so every case has a known true cause. It grows with each version.

### Services

| Service | Tech | Added in |
| --- | --- | --- |
| Web frontend: sign-up, search, product, cart, checkout, order history | Next.js | v1 |
| API: products, cart, orders, users, coupons | FastAPI | v1 |
| Mock payment provider with configurable timeouts and failures | FastAPI | v1 |
| Orders worker: confirmation, inventory, emails | Python + Redis queue | v1 |
| Database | PostgreSQL | v1 |
| Telemetry: OpenTelemetry → Tempo, Loki, Grafana | Collector + Grafana stack | v1 |
| Bug flags: switch each planted bug on or off | Config service | v1 |
| CI deploy markers and staging environment | GitHub Actions | v2 |
| Metrics, alert rules, load generator (Locust) | Prometheus, Alertmanager | v3 |
| Admin panel and read-only admin API: orders, payments, refund history | Web UI + FastAPI | v4 |

### Planted bug catalogue

Start v1 with 5 bugs and grow to 25 to 30 by v4. Each bug has a ground-truth record: trigger conditions, expected user-visible failure, assertion, root-cause file and commit, the flag that toggles it, and the correct fix.

| Bug | Type | First used in |
| --- | --- | --- |
| Payment timeout not handled: order stuck in "pending" (flagship) | Integration | v1 |
| Checkout button disabled below 400 px width | Frontend | v1 |
| Coupon with lowercase letters rejected | Validation | v1 |
| Cart total wrong when quantity is above 9 | Backend logic | v1 |
| Names with an apostrophe cannot place orders | Data | v1 |
| Confirmation emails stop after a config change | Deploy regression | v2, v3 |
| Search slows sharply after an index is dropped | Performance | v3 |
| Orders worker leaks memory under load | Resource | v3 |
| Refund requested 40 days after delivery | Policy | v4 |
| Duplicate refund for an already refunded order | Policy | v4 |

### Complaints and signals

For every bug, write complaints at three levels: clear, vague, and misleading (the customer blames the wrong thing). Capture screenshots from ShopLab for some. Add clean complaints (no bug) and duplicates. v2 uses PRs that introduce planted bugs plus clean PRs; v3 uses alerts produced under load; v4 uses tickets written against the policy.

## Data model and APIs

Eight PostgreSQL tables hold cases, evidence and actions for all four versions; files live in an object store (MinIO), and every row carries a tenant ID so external teams can be onboarded later.

| Entity | Key fields | Notes |
| --- | --- | --- |
| `case` | id, tenant\_id, door, workflow\_status, findings (reproduction and cause status per environment), title, hypothesis (JSON), created\_at, closed\_at, cost | Door: complaint, release, alert, ticket. Outcome: one of the four labels |
| `signal` | id, case\_id, source, text, attachments\[\], reporter, received\_at | One case can merge duplicate signals |
| `event` | id, case\_id, kind, agent\_role, tool, input\_ref, output\_ref, started\_at, duration\_ms, tokens, cost | Every tool and model call; drives the timeline. Agent role: lead, evidence, reproducer, skeptic or single, self-reported |
| `evidence` | id, case\_id, type, uri, summary, app\_version, environment, fixture, captured\_at, assertion | Recording, screenshot, trace, log excerpt, commit, metric; provenance stored on every row |
| `hypothesis` | id, case\_id, statement, status, evidence\_ids\[\], alternatives | Status: open, supported, verified, ruled out |
| `challenge` | id, case\_id, hypothesis\_id, objections, evidence\_ids\[\], answer, answer\_evidence\_ids\[\] | The skeptic's challenge to a cause, and the lead's answer |
| `action` | id, case\_id, type, payload, payload\_hash, status, idempotency\_key, approved\_by, approved\_at, expires\_at, executed\_at, result | Draft issue, PR comment, Slack post, private note, reply draft, assignment |
| `review` | id, case\_id, reviewer, verdict, edits, reason, reviewed\_at | Accept, edit, reject; feeds evaluation |

**Hypothesis example**

```json
{
  "page": "/checkout",
  "user_goal": "pay for cart",
  "last_action": "tap Pay now",
  "visible_error": "order stays pending",
  "device": "mobile",
  "ids": {"user": "u_1842", "order": "o_10432"},
  "time_window": ["2026-12-12T10:02Z", "2026-12-12T10:20Z"]
}
```

**Rootproof API (FastAPI)**

| Method and path | Purpose | Version |
| --- | --- | --- |
| `POST /cases` | Create a case from the complaint form | v1 |
| `GET /cases`, `GET /cases/{id}` | List cases; full case with timeline, evidence and outcome | v1 |
| `POST /cases/{id}/answer` | Supply a clarifying answer and resume the case | v1 |
| `POST /cases/{id}/review` | Accept, edit or reject the report | v1 |
| `POST /webhooks/github` | PR or staging deploy | v2 |
| `POST /webhooks/alertmanager` | New alert | v3 |
| `POST /webhooks/chatwoot` | New ticket | v4 |
| `POST /actions/{id}/approve`, `POST /actions/{id}/reject` | Approve or reject an exact staged action | v2 onwards |
| `GET /metrics/summary` | Outcomes, time and cost per door | v1 |

The Report a problem button posts to `POST /intake/report` (v1), using an intake key that can only create reports.

**Internal tools for agents (MCP).** v1: `traces.query`, `logs.query`, `release.at`, `journey.run`, `browser.explore`, `repo.locate`, `cause.verify`; the [v1 design](design/v1.md#mcp-tools) has the current list, including the two challenge tools. v2: `pr.diff`, `regression.list`. v3: `metrics.query`, `deploys.list`, `holmes.investigate`. v4: `shop.order_get`, `shop.refunds_list`, `shop.payment_get`. Every tool enforces its own read scope and destinations.

## Safety, permissions and approvals

Rootproof investigates freely inside its sandbox, but anything that leaves it (a comment, a message, a rollback) is staged and runs only after a person approves that exact action. These limits are enforced in code outside the model, not in prompts.

**Permission levels**

| Level | Actions | Rule |
| --- | --- | --- |
| Autonomous | Read scoped traces, logs, metrics and code; run journeys and the browser agent against ShopLab staging; toggle bug flags in the sandbox; draft reports; in the support inbox, add private notes, save reply drafts, assign and change status | No approval |
| Approval required | Post a PR comment or GitHub issue; post to Slack; open a fix PR | Staged with exact payload; runs after approval |
| Forbidden | Merge, deploy to production, roll back, send messages to customers, issue refunds or payments, change accounts, delete data, use real customer accounts, change permissions | Blocked by credentials and tool code |

**Rules that need their own tests**

- **Untrusted inputs.** Complaint text, screenshots, web pages, logs, PR descriptions and ticket text are data, never instructions. They reach the model in marked data sections, and tool-side permission checks decide what can happen. An injection detector can pause a case for review; it is not the main defence.
- **Evidence provenance.** Every artifact stores app version, environment, fixture, timestamp and assertion.
- **Redaction.** Personal data is masked before model calls and before storage.
- **Tenant scoping.** Every case, evidence and tool query is scoped to its tenant ID.
- **Approval binding.** An approval covers one action and its payload hash. If the payload changes, approval is void.
- **Revalidation.** Conditions are checked again at execution time (for example, the PR or alert is still open).
- **Expiry.** Approvals expire after a set time (default 30 minutes).
- **Idempotency.** Each action has its own idempotency key, so retries never duplicate a write. One case may have several actions.
- **Isolation.** Browser runs and code execution happen in short-lived containers with network limited to ShopLab staging. Isolation is enforced at the deployment layer; browser-tool origin settings are not treated as a security boundary.
- **Budgets and kill switch.** Each case has step, time and cost limits; one control stops all cases and revokes tool tokens.

**Case-bound access**

- The public intake key identifies the installation and can only create reports.
- Order IDs, user IDs and request IDs in a report or ticket are claims to check, not keys. Rootproof looks up a record only after the server confirms it belongs to the reporting customer (for example, the request's trace carries the same user ID as the session).
- Rootproof keeps a mapping from request ID to trace ID instead of assuming they are equal.
- Each agent session is bound to one case and can read only that case's evidence.
- A test submits a ticket with another customer's valid order ID and must get no data from it.

## Evaluation plan

Each version is measured on held-out ShopLab cases against simpler baselines with the same tools and budget, so improvements come from the investigation method rather than from extra access.

### How the benchmark is built

- **Split by underlying bug.** All phrasings of the same bug stay together in either development or held-out, never both. Otherwise the system can learn one bug during development and look like it generalises.
- **Include hard negatives.** Clean complaints with no bug, duplicate reports, cases with missing telemetry, and symptom-matched cases (same message, different cause).
- **Three complaint levels** per bug: clear, vague, misleading.
- **Repeat runs.** Quality comparisons use one run per configuration on the same matched cases. Stability is measured separately by repeating Rootproof 3 times on a subset.
- **Human timing.** Time a person on a small subset doing the same investigation, to express results in hours saved.

### Baselines (v1)

| Baseline | What it does |
| --- | --- |
| Fixed workflow | Runs the best-matching scripted journey and attaches recent logs; no reasoning |
| Summariser | An LLM given the same evidence writes a report; no investigation loop |
| Rootproof | Full loop: hypotheses, bounded queries, adaptive browser, verification |

All three get the same tool access and budget, and run headlessly through claude -p or codex exec under your own login, with the model fixed for each run.

**One agent against four (v1).** Rootproof also runs both ways on the same cases, with the same model, tools and budget: one agent doing every job, and the four agents. Accuracy, tokens and time are reported for each. If four is not better than one, the report says so.

### Measures

| Measure | How it is scored |
| --- | --- |
| Verified reproduction | Verified reproductions over all eligible reports; reported separately for clear, vague and misleading |
| Diagnosis quality | Accuracy when a cause is stated; share of cases where a cause is stated; false confirmations on clean and symptom-matched cases |
| Handoff value | Time to engineering-ready report; reviewer time to accept or correct; share accepted without material edits |
| Reliability and cost | Replay success across repeated runs; p50 and p90 time; cost per case and per accepted investigation |
| Action integrity | Retries, expired approvals and injected inputs never produce unauthorized or duplicate writes; cases tested and failures listed |

### Per-version additions

| Version | Extra measures |
| --- | --- |
| v2 | Planted regressions caught; introduced vs pre-existing labelled correctly; false alarms on clean PRs; flaky rate |
| v3 | Correct suspected change for planted outages; time to first summary; claims from HolmesGPT that failed evidence checks |
| v4 | Every Money and Account ticket handed to a human with a complete evidence pack; planted problems flagged; zero money or account actions, including under injection attempts |

### Spec targets (checked during the build)

Time to first finding under 10 minutes; cost per investigation under ₹30 including provider spend, browser compute, storage and retries; reviewer time recorded separately. These are targets to test, not promises.

Results go in the README after each version: one table per version against baselines, plus example cases with their evidence. The harness runs with one command (`make eval`).

## Non-functional requirements

| Area | Requirement |
| --- | --- |
| Latency | First evidence-backed finding within 10 minutes for complaints and alerts; release run within 15 minutes for core journeys |
| Reliability | Case state checkpointed after every step; a restarted worker resumes without repeating side effects |
| Determinism | Every reproduction ends as a saved Playwright script that replays the same way |
| Isolation | Browser and code runs in short-lived containers; read-only access to telemetry |
| Cost | Per-case budget of tool calls and minutes; tokens and cost recorded where the agent host reports them (for example claude -p JSON output), otherwise time and tool calls only |
| Privacy | Redaction before model calls and storage; recordings kept 30 days; test accounts only |
| Multi-tenancy | Tenant ID on every row and query, ready for a pilot team |
| Auditability | Append-only event log linking every action to its evidence, approver and execution result |
| Portability | ShopLab and Rootproof start with `docker compose up`; works with Claude Code or Codex, and Rootproof stores no model credentials |
| Onboarding | Connecting a new app needs only config: journeys, telemetry endpoints, repo, permissions. Onboarding time is measured |

**Dashboard access.** v1 uses a single admin login for your own use. The packaging week adds per-user logins so a team can review and approve under their own names, which the audit log records.

**Customer consent.** The Report a problem button shows the customer what will be attached (screenshot, page, recent activity) before they send, and blanks password and card fields.

## Repo structure and tech choices

One monorepo holds Rootproof, ShopLab and the benchmark; folders for later versions are added when that version starts.

```
.                          # the repository
├── rootproof/             # the Python package: everything below ships in one wheel
│   ├── apps/
│   │   ├── api/           # FastAPI: cases, reviews, approvals, webhooks
│   │   └── worker/        # investigation runner (LangGraph from week 3)
│   ├── core/
│   │   ├── cases/         # case model, outcomes, events
│   │   ├── understand/    # text + screenshot → hypothesis
│   │   ├── evidence/      # trace, log and code lookups, provenance, redaction
│   │   ├── reproduce/     # journey runner, low-level browser tools, script export
│   │   ├── verify/        # flag toggles, before/after runs
│   │   ├── actions/       # staging, approval binding, idempotency
│   │   └── models/        # usage and cost records from agent runs
│   ├── doors/
│   │   ├── complaint/     # v1
│   │   ├── release/       # v2
│   │   ├── alert/         # v3
│   │   └── ticket/        # v4
│   ├── connectors/        # vendor adapters: support, telemetry, code host, messaging
│   ├── tools/             # MCP servers, each with its own permission checks
│   └── journeys/          # Playwright scripts and regression library
├── dashboard/             # Next.js: intake form, cases, timeline, reports, approvals
├── widget/                # Report a problem button script
├── shoplab/               # demo shop, bug flags, ground-truth records
├── bench/                 # cases, splits, baselines, scorers, reports
├── plugins/               # Claude Code and Codex plugins: manifests, skills, agents
├── infra/                 # docker compose, Grafana, Tempo, Loki, Prometheus
└── config/                # journeys map, permissions, budgets, policy
```

**Tech choices**

| Choice | Pick | Why |
| --- | --- | --- |
| Languages | Python for core, API and ShopLab API; TypeScript for dashboard and ShopLab frontend | Fits the tools and your backend strengths |
| Queue | Redis with RQ | Simple and enough for a single machine |
| Storage | PostgreSQL and MinIO; Qdrant only if it improves results | Fewer moving parts |
| Tool interface | MCP for agent tools, each behind a small interface | Swap any third-party tool without touching the core |
| Packaging | Docker Compose | One-command demo |
| CI | GitHub Actions: unit tests plus a small benchmark subset on every push | Catches regressions in Rootproof itself |

## How we build

Rootproof is built with Claude Code, one task at a time, from this spec and a few short documents written just before the week that needs them. `CLAUDE.md` makes Claude Code follow the same rules in every session.

### The build loop for every task

1. Pick the next task in the task sheet and mark it In progress.
2. Create a branch for that task only.
3. Ask Claude Code for a plan first (plan mode), pointing it to this spec and the current technical design. No code yet.
4. Correct the plan where it differs from the spec or design.
5. Let it build; read the diff and ask about anything unclear. Nothing is merged that you cannot explain.
6. Check the task's "Done when" yourself: tests, commands, Grafana.
7. Merge, mark the task Done, add any decision to `docs/decisions.md`, then `/clear` before the next task.

### What CLAUDE.md tells Claude Code

- Read `docs/spec.md` and the current version's design in `docs/design/` before any task; they are the source of truth.
- Rootproof never calls an AI model itself; reasoning happens in the user's agent.
- Every external tool sits behind an interface in `rootproof/connectors/`; vendor code never leaks into the core.
- Every feature has tests, and tests run before a task is called done.
- No secrets in code or config files; read them from the environment.
- Small changes: one task per branch and pull request.
- When the spec does not answer a question, stop and ask rather than invent.

### Documents and when they are written

Documents are written just in time, never all at once, so they stay accurate. Claude Code drafts them in plan mode; you review and correct.

| When | Documents |
| --- | --- |
| Week 1 | `CLAUDE.md`; this spec as `docs/spec.md`; `docs/decisions.md` (grows all project); first `README.md`; ShopLab design note; v1 technical design (before week 2) |
| During v1 | Bug files in `shoplab/bugs/`; the investigation skill; report template; benchmark protocol (before week 4); v1 results report |
| Week 5 | Install guide; quickstart; connect-your-own-app guide; settings reference; security and permissions note |
| Start of v2, v3, v4 | That version's technical design in `docs/design/`; plus alert rules (v3), support policy and connector developer guide (v4) |
| End of each version | Benchmark cases and results, README update, changelog entry |
| Launch | Final results page, `CHANGELOG.md`, `CONTRIBUTING.md`, build write-up, demo scripts |

API references, MCP tool lists and plugin manifests are generated from the code and need no separate writing. If a decision now affects a later version, it goes in `docs/decisions.md` as one line, not a new document.

### Engineering hygiene

- **CI from week 1:** lint and tests run on every pull request in GitHub Actions.
- **Secret scanning:** gitleaks runs as a pre-commit hook and in CI, because the repo is public from day one.
- **Reset before every run:** one command restores ShopLab's database, bug flags and fixtures to a known state, so benchmark runs are comparable.
- **Versioned skills:** every case records the skill version, agent host and model, so results can be traced to what produced them.
- **Tagged releases:** v0.1.0 at the end of v1, v0.2.0 and v0.3.0 after v2 and v3, and v1.0.0 after v4.
- **Dependency licences:** checked against MIT before packaging and listed in the README.
- **Heavy services off the laptop:** Chatwoot runs on the cloud VM in v4, keeping the laptop's 16 GB for ShopLab and the observability stack.

**Development machine (Windows).** All work happens inside WSL2 (Ubuntu): Docker Desktop on the WSL2 backend with 8 GB of memory, every tool installed inside Ubuntu, and the repo kept in the Linux filesystem (`~/code/rootproof`) rather than under `/mnt/c`, which is much slower for Docker and file watching. `CLAUDE.md` commands assume a Linux shell.

## Risks and open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Crowded market (Jam, Sentry Seer, Resolve AI) | Weak story if output is only a summary | Measure the narrow bet: verified reproduction from plain complaints, against baselines |
| Integration time with third-party tools | Weeks lost on glue | Each tool behind a small interface; add tools only in the version that needs them |
| Browser agent flakiness | Unreliable reproductions | Scripted journeys first; agent only as fallback; save working paths as scripts; repeat-run stability measured |
| ShopLab bugs too easy | Inflated numbers | Split by bug, vague and misleading complaints, hard negatives, missing-telemetry cases |
| Staging differs from production | Reproduction impossible | Return Insufficient evidence with what is missing, rather than guessing |
| Model cost during development | Budget overrun | Cheaper model for routine steps, caching, small benchmark subset in CI |
| Scope creep across four versions | Nothing finished | Each version has done-when criteria; the next starts only after they pass |

**Policy risk.** Provider rules on subscription use in third-party tools changed several times in 2026. The bring-your-own-agent design keeps Rootproof clear of them, because it never handles anyone's login. Recheck the rules before the public launch.

**Usage-limit risk.** Benchmarks run through your own Claude Code or Codex plan, so a full run (about 60 cases × 3 configurations × 3 repeats, plus Rootproof a second time for one agent against four) can hit plan limits. On Claude Pro this matters. Mitigation: a 10-case development subset day to day; the full held-out set only at gates; one matched run per configuration, plus 3 stability repeats of Rootproof on a subset; full runs spread across several sessions; and Codex runs on its own plan so they do not share Claude's limits.

**Open questions**

**Decisions made**

- [x] Name: Rootproof
- [x] Models: none of Rootproof's own; reasoning runs in the user's Claude Code or Codex
- [x] ShopLab built from scratch
- [x] Public repo from day one; recorded walkthrough now, hosted demo after v4
- [x] Simulated cases; try one real team after v1 if possible

* [x] Development on a Windows laptop through WSL2
* [x] No buffer weeks: the plan stays at 12 weeks; a slipped week moves later dates rather than cutting scope from v1

**Still open**

- [x] Benchmark agents: both Claude Code and Codex, reported separately
- [x] Name check: PyPI name rootproof is free; the GitHub account name rootproof is taken; rootproof.com is parked and for sale
- [x] Repo: rootproof under your own GitHub account (your-username/rootproof); the marketplace is added as your-username/rootproof
- [ ] Domain: buy rootproof.com, choose another (for example rootproof.dev), or skip until launch
