# Rootproof

Rootproof turns a vague report that something is broken into a verified, evidence-backed
answer an engineer can act on. When it cannot verify one, it says so.

Give it a customer complaint such as "my order stays pending after I pay". The goal is to
reproduce the bug, link it to the exact trace, logs and code, prove the cause by switching it
off, and write the engineering report. The reasoning runs in your own Claude Code or Codex;
Rootproof supplies the tools and keeps the evidence.

**Status: early development.** So far this repo holds ShopLab, the demo shop that
Rootproof will investigate, and its telemetry stack. Rootproof itself is not built yet.
The plan is in [docs/spec.md](docs/spec.md).

## Run ShopLab

ShopLab is deliberately buggy and must never be reachable from outside this machine.

You need Docker, [uv](https://docs.astral.sh/uv/), Node 24 and `make`. On Windows, use WSL2 and keep
the repo in the Linux filesystem (for example `~/code`), not under `/mnt/c`.

```sh
make setup   # Python and frontend dependencies, and git hooks
make up      # build and start everything
make smoke   # buy something, force a payment timeout, check the trace and logs
make e2e     # browser tests
uv run rootproof reset   # put the shop's data back to the start
make journeys   # run the five customer journeys in a browser (erases the shop's data)
```

| Address | What it is |
| --- | --- |
| http://localhost:3000 | ShopLab, the shop itself |
| http://localhost:8000/docs | ShopLab API |
| http://localhost:8001/docs | Mock payment provider |
| http://localhost:8002/docs | Bug flags |
| http://localhost:3001/explore | Grafana, for traces (Tempo) and logs (Loki) |
| http://localhost:9001 | MinIO console |

Everything listens on localhost only. The default passwords are for local use.

The seeded test accounts are `asha@shoplab.test`, `ben@shoplab.test` and `nora@shoplab.test`,
all with the password `shoplab-demo`. The coupons are `WELCOME10` and `FLAT200`.

```sh
# Make every payment time out, then put it back.
curl -X PUT localhost:8001/config -H 'content-type: application/json' -d '{"mode":"timeout"}'
curl -X POST localhost:8001/config/reset
```

## Licence

[MIT](LICENSE)
