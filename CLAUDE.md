# Rootproof

Rootproof turns a customer complaint into a verified, evidence-backed bug report. ShopLab
(`shoplab/`) is the demo shop it investigates.

New here? Read `docs/handoff.md` first: it says what is done, what is tested and what is next.

## Rules

- Read `docs/spec.md`, and the current version's design (`docs/design/v1.md`), before any
  task. They are the source of truth. `docs/decisions.md` records where we
  settled something the spec left open or got out of date.
- Rootproof never calls an AI model itself. Reasoning happens in the user's agent, split between
  [four agents](docs/design/v1.md#agents).
- The server enforces every rule whichever agent calls. An agent's role is self-reported: record
  it, never use it for access control.
- Every external tool sits behind an interface in `rootproof/connectors/`. Vendor code never leaks
  into the core.
- Every feature has tests, and tests run before a task is called done.
- Keep README.md current. Every pull request that changes what works, how to set up, commands,
  addresses, status or design updates README.md in the same pull request. If nothing in it needs
  changing, say so in the pull request description.
- No secrets in code or config files. Read them from the environment.
- Before planning a task, and again before calling it done, compare it with `docs/spec.md` and
  the task's "Done when", and report any difference.
- Small changes: one task per branch and pull request.
- When the spec does not answer a question, stop and ask rather than invent.

## Build loop

1. Take one task and create a branch for it.
2. Plan first, against the spec and design. Write no code until the plan is approved.
3. Build it, with tests.
4. Run `make lint` and `make test`, and `make smoke` if services changed. Then check the
   task's own "Done when".
5. Check that README.md is current (see Rules), then open a pull request. Add any decision to
   `docs/decisions.md` as one line.

## Commands

Commands assume a Linux shell. On Windows that is WSL2, with the repo under `~/code`.

| Command | What it does |
| --- | --- |
| `make setup` | Install dependencies and git hooks |
| `make up` / `make down` | Start or stop the whole stack |
| `make wipe` | Stop it and delete the local data |
| `make test` | Tests, against real PostgreSQL and Redis |
| `make lint` / `make format` | Check or fix style |
| `make lint-web` | Lint, type check and unit test the frontend |
| `make smoke` | End-to-end check of the running stack |
| `make e2e` | Browser tests against the running stack |
| `make secrets` | Scan git history for secrets |

## Things that are easy to get wrong

- **Bug flags must not leak.** Shop code refers to a flag only by its ID (`B001`). What the
  bug is stays in `shoplab/backend/shoplab/flags/registry.py` and `shoplab/bugs/`. Flag reads
  are kept out of traces and logs, because an investigating agent reads those.
- **A flag branch has one place and a fixed shape**: a plain `if`/`else`, whole buggy path on
  one side, whole correct path on the other. See `docs/design/v1.md`.
- **Never log personal data.** User and order IDs are fine. Names, emails and addresses are not.
- **Money is an integer number of paise**, never a float.
- **Changing `schema.sql` or `seed.py`** needs `make wipe` and then `make up`. Seeding skips a
  database that already has tables.
