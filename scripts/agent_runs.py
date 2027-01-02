"""Runs the real agents on planted cases, one at a time, and appends each result to a file.

    uv run python scripts/agent_runs.py --case B001 --mode four --out results.jsonl

Needs the stack (`make up`), Claude Code signed in, and ROOTPROOF_DATABASE_URL. Every run is a new
session in an empty folder, with no shell, files or web and no servers but Rootproof's, so the
agents can't read the answers. Each run resets the shop. These are development runs, not the
benchmark.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import yaml

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugins/claude-code"
PREFIX = "mcp__plugin_rootproof_rootproof__"
CLEAN = "clean"
# What the customer writes. Vague on purpose: it says what they saw and nothing that only the
# bug file knows.
COMPLAINTS = {
    "B001": "I tried to buy something and it just says pending. It never changes. Did it work?",
    "B002": "I can't finish my order. The button to place it does nothing when I press it.",
    "B003": "My discount code doesn't work in your shop. I was told it would take money off.",
    "B004": "The total in my cart looks wrong. I added it up myself and it is not the same.",
    "B005": "Your shop won't let me order. I fill everything in and then it says it went wrong.",
    "S001": "I paid for my order but it has said pending ever since. What is going on?",
    CLEAN: "Something went wrong when I was shopping with you yesterday. Please look into it.",
}
REPORTERS = {"B005": "u_nora"}  # the customer that the bug happens to


def rootproof(tenant: str, *args: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "rootproof.apps.cli", *args],
        env=os.environ | {"ROOTPROOF_TENANT": tenant},
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def record_of(case: str) -> dict | None:
    return (
        None if case == CLEAN else yaml.safe_load((ROOT / f"shoplab/bugs/{case}.yaml").read_text())
    )


def make_case(tenant: str, case: str) -> str:
    """A case whose test runs have the planted cause. Only the database knows which."""
    record = record_of(case)
    if record:
        switch = record["switch"]
        option = ["--flag", switch["flag"]] if "flag" in switch else ["--stop", switch["service"]]
        rootproof(tenant, "scenario", "set", *option)
    reporter = REPORTERS.get(case, "u_asha")
    return rootproof(tenant, "case", "new", "--reporter", reporter, "--text", COMPLAINTS[case])


def investigate(tenant: str, case_id: str, mode: str, model: str, timeout_s: int) -> list[dict]:
    """The session's messages."""
    settings = {"disableClaudeAiConnectors": True, "autoMemoryEnabled": False}
    command = [
        "claude", "-p", f"/rootproof:investigate {case_id}",
        "--plugin-dir", str(PLUGIN),
        "--model", model,
        "--setting-sources", "",
        "--settings", json.dumps(settings),
        "--tools", "Agent" if mode == "four" else "",
        "--allowedTools", f"{PREFIX}*", *(["Agent"] if mode == "four" else []),
        "--output-format", "stream-json", "--verbose",
    ]  # fmt: skip
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDECODE")}
    # Wait for Rootproof's server. Without its tools the lead can only give up.
    env |= {"MCP_CONNECTION_NONBLOCKING": "0", "MCP_CONNECT_TIMEOUT_MS": "60000"}
    with tempfile.TemporaryDirectory(prefix="rootproof-run-") as empty:
        try:
            done = subprocess.run(
                command,
                cwd=empty,
                env=env | {"ROOTPROOF_TENANT": tenant},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            out, error = done.stdout, done.stderr
        except subprocess.TimeoutExpired as late:
            out, error = (late.stdout or b"").decode(), f"ended after {timeout_s} s"
    messages = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    return [*messages, {"type": "stderr", "text": error[-2000:]}]


def of_type(messages: list[dict], kind: str) -> list[dict]:
    return [m for m in messages if m.get("type") == kind]


def matches(suspect: dict | None, record: dict) -> bool:
    return suspect in record["switch"]["targets"]


def result_of(case: str, mode: str, case_id: str, messages: list[dict]) -> dict:
    with psycopg.connect(os.environ["ROOTPROOF_DATABASE_URL"]) as conn:
        outcome, version, model, host, budget = conn.execute(
            "SELECT outcome, skill_version, model, agent_host, budget FROM cases WHERE id = %s",
            (case_id,),
        ).fetchone()
        causes = conn.execute(
            "SELECT status, suspect, statement FROM hypotheses WHERE case_id = %s ORDER BY id",
            (case_id,),
        ).fetchall()
        challenges = conn.execute(
            "SELECT objections, answer FROM challenges WHERE case_id = %s ORDER BY created_at",
            (case_id,),
        ).fetchall()
        calls = conn.execute(
            "SELECT agent_role, count(*) FROM events WHERE case_id = %s GROUP BY 1", (case_id,)
        ).fetchall()
        refused = conn.execute(
            "SELECT agent_role, tool, output_ref FROM events WHERE case_id = %s AND output_ref IN"
            " ('not_bound', 'wrong_state', 'budget_exhausted', 'challenge_required', 'invalid',"
            " 'not_found', 'out_of_scope', 'unavailable', 'internal') ORDER BY started_at",
            (case_id,),
        ).fetchall()
        report = conn.execute(
            "SELECT content FROM reports WHERE case_id = %s", (case_id,)
        ).fetchone()
    record = record_of(case)
    named = [c["suspect"] for c in report[0]["named_causes"]] if report else []
    # Right: the planted cause was verified and nothing else named, or, with no bug, none named.
    if record:
        right = outcome == "cause_verified" and all(matches(s, record) for s in named)
    else:
        right = outcome == "insufficient_evidence"
    ended = (of_type(messages, "result") or [{}])[-1]
    started = next((m for m in messages if m.get("subtype") == "init"), {})
    limits = [m.get("rate_limit_info", {}) for m in of_type(messages, "rate_limit_event")]
    per_model = ended.get("modelUsage") or {}
    return {
        "case": case,
        "mode": mode,
        "case_id": case_id,
        "skill_version": version,
        "model": model,
        "models_used": sorted(per_model),
        "host": host,
        "outcome": outcome,
        "right": right,
        "named": named,
        "causes": [{"status": s, "suspect": p, "statement": t} for s, p, t in causes],
        "challenges": [{"objections": o, "answer": a} for o, a in challenges],
        "took_part": report[0]["agents"]["took_part"] if report else None,
        "tool_calls": {role or "none": n for role, n in calls},
        "refused": [" ".join(filter(None, row)) for row in refused],
        "budget_used": budget and budget["used"],
        "agent_seconds": round((ended.get("duration_ms") or 0) / 1000),
        "tokens": {
            kind: sum(m.get(kind, 0) for m in per_model.values())
            for kind in ("inputTokens", "outputTokens", "cacheReadInputTokens",
                         "cacheCreationInputTokens")
        },
        "list_price_usd": ended.get("total_cost_usd"),
        "plan": limits[-1] if limits else None,
        "tools_seen": [t for t in started.get("tools", []) if not t.startswith(PREFIX)],
        "servers": [s.get("name") for s in started.get("mcp_servers", [])],
        "ended": ended.get("subtype"),
        "error": None if ended.get("subtype") == "success" else messages[-1]["text"],
    }  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--case", required=True, choices=COMPLAINTS)
    parser.add_argument("--mode", required=True, choices=["four", "one"])
    parser.add_argument("--model", default="opus")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--transcripts", type=Path, help="a folder to keep each session in")
    parser.add_argument("--timeout", type=int, default=2400, help="seconds for the session")
    args = parser.parse_args()

    tenant = f"run-{uuid.uuid4().hex[:12]}"
    case_id = make_case(tenant, args.case)
    began, clock = datetime.now(UTC), time.monotonic()
    messages = investigate(tenant, case_id, args.mode, args.model, args.timeout)
    seconds = round(time.monotonic() - clock)
    if args.transcripts:
        args.transcripts.mkdir(parents=True, exist_ok=True)
        kept = args.transcripts / f"{args.case}-{args.mode}-{case_id}.jsonl"
        kept.write_text("\n".join(map(json.dumps, messages)))
    result = result_of(args.case, args.mode, case_id, messages)
    lost = any(m.get("terminal_reason") == "api_error" for m in of_type(messages, "result"))
    if lost or not result["tool_calls"]:
        # The session lost the model, or never reached the case: it says nothing about the agents.
        why = "the connection to the model was lost" if lost else "the case was never opened"
        print(f"broken: {args.case} {args.mode}: {why}", file=sys.stderr)
        return 3
    line = {"at": began.isoformat(timespec="seconds"), "seconds": seconds} | result
    with args.out.open("a") as out:
        out.write(json.dumps(line) + "\n")
    print(
        json.dumps({k: v for k, v in line.items() if k not in ("causes", "challenges")}, indent=1)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
