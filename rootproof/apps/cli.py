"""The `rootproof` command: what a person does outside the agent."""

import argparse
import json
import os
import re
import sys
from dataclasses import asdict
from pathlib import Path

from rootproof.connectors import postgres
from rootproof.connectors.case_store import StoreFailure
from rootproof.connectors.git_code import ShopLabCode
from rootproof.connectors.playwright_browser import PlaywrightBrowser
from rootproof.connectors.postgres.store import PostgresCaseStore
from rootproof.connectors.shoplab_environment import STOPPABLE, ShopLabEnvironment
from rootproof.connectors.shoplab_switches import ShopLabSwitches
from rootproof.connectors.tempo_loki import TempoLoki
from rootproof.connectors.test_environment import EnvironmentFailure
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits
from rootproof.core.cases.observe import Observability
from rootproof.core.masking import Masker
from rootproof.core.reproduce.assertions import Assertion
from rootproof.core.reproduce.runner import run_journey
from rootproof.core.reproduce.testbed import Testbed
from rootproof.journeys.shoplab import JOURNEYS, fixtures

PARAMS = ("account", "product", "quantity", "coupon", "payment")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rootproof")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset", help="put the test environment back to its starting data")
    reset.add_argument("--wait", type=float, default=180, help="seconds to wait for another run")
    commands.add_parser("mcp", help="serve Rootproof's tools to one agent session, over stdio")
    case = commands.add_parser("case", help="create or stop cases")
    actions = case.add_subparsers(dest="action", required=True)
    new = actions.add_parser("new", help="create a case for a complaint, and print its ID")
    new.add_argument("--reporter", required=True, help="the customer's user ID")
    new.add_argument("--text", required=True, help="the complaint")
    new.add_argument("--claimed-id", action="append", help="an ID the complaint mentions")
    stop = actions.add_parser("stop", help="the kill switch: no tool works on a stopped case")
    which = stop.add_mutually_exclusive_group(required=True)
    which.add_argument("case_id", nargs="?")
    which.add_argument("--all", action="store_true", help="stop every case")
    scenario = commands.add_parser(
        "scenario", help="set up the failing situation that new cases copy"
    )
    changes = scenario.add_subparsers(dest="action", required=True)
    setting = changes.add_parser("set", help="what is broken while a test runs")
    setting.add_argument("--flag", action="append", help="a bug flag to switch on")
    setting.add_argument("--stop", action="append", help="a service to stop, such as worker")
    changes.add_parser("clear", help="nothing switched on or stopped")
    report = commands.add_parser("report", help="print a finished case's report, as JSON")
    report.add_argument("case_id")
    commands.add_parser("migrate", help="create or update Rootproof's own database")
    commands.add_parser("fingerprint", help="print a digest of each part that a reset puts back")
    journey = commands.add_parser("journey", help="run a journey; it resets the environment first")
    journey.add_argument("name", choices=[*JOURNEYS, "all"])
    journey.add_argument("--device", choices=["desktop", "mobile", "both"], default="desktop")
    for name in PARAMS:
        journey.add_argument(f"--{name}", type=int if name == "quantity" else str)
    journey.add_argument(
        "--assert", dest="assertion", help="what should happen, as JSON: see docs/design/v1.md"
    )
    journey.add_argument("--wait", type=float, default=180, help="seconds to wait for another run")
    journey.add_argument("--json", action="store_true", help="print each run's full result")
    return parser


def _journeys(args: argparse.Namespace) -> int:
    given = {name: getattr(args, name) for name in PARAMS if getattr(args, name) is not None}
    devices = ["desktop", "mobile"] if args.device == "both" else [args.device]
    names = list(JOURNEYS) if args.name == "all" else [args.name]
    runs = []
    for name in names:
        journey = JOURNEYS[name]
        # With "all", each journey takes the values it has a use for.
        params = {k: v for k, v in given.items() if args.name != "all" or k in journey.allowed}
        runs += [(journey, params | {"device": device}) for device in devices]
    assertion = None
    try:
        if args.assertion:
            assertion = Assertion.parse(json.loads(args.assertion))
        for journey, params in runs:  # refuse before anything is reset
            values = journey.values(params)
            if assertion:
                journey.takes(assertion, values)
    except ValueError as refused:
        print(f"rootproof: {refused}", file=sys.stderr)
        return 2

    passed = True
    for journey, params in runs:
        result = run_journey(
            journey,
            ShopLabEnvironment(),
            PlaywrightBrowser(),
            params,
            wait_s=args.wait,
            assertion=assertion,
        )
        passed = passed and result.result == "pass"
        if args.json:
            print(json.dumps(asdict(result)))
        else:
            reason = f"  {result.reason}" if result.reason else ""
            print(f"{result.result:5}  {journey.name:13}  {params['device']}{reason}")
    return 0 if passed else 1


def _migrate() -> int:
    needed = ("ROOTPROOF_DATABASE_ADMIN_URL", "ROOTPROOF_APP_PASSWORD")
    if missing := [name for name in needed if not os.environ.get(name)]:
        print(f"rootproof: set {' and '.join(missing)}", file=sys.stderr)
        return 2
    try:
        applied = postgres.migrate(*(os.environ[name] for name in needed))
    except postgres.MigrationError as refused:
        print(f"rootproof: {refused}", file=sys.stderr)
        return 1
    print("\n".join(f"applied {name}" for name in applied) or "nothing to do")
    return 0


def _cases(args: argparse.Namespace) -> int:
    """The commands that use cases. They run as Rootproof's normal user, never its owner."""
    url = os.environ.get("ROOTPROOF_DATABASE_URL")
    if not url:
        print("rootproof: set ROOTPROOF_DATABASE_URL", file=sys.stderr)
        return 2
    mask = Masker(
        names=[name for _, name in fixtures.ACCOUNTS.values()], addresses=[fixtures.ADDRESS]
    )
    store = PostgresCaseStore(url, os.environ.get("ROOTPROOF_TENANT") or "local", mask)
    try:
        if store.users() != (postgres.APP_ROLE, postgres.APP_ROLE):
            print(
                f"rootproof: ROOTPROOF_DATABASE_URL must log in as {postgres.APP_ROLE}, "
                "not as the database's owner or another user",
                file=sys.stderr,
            )
            return 2
        if args.command == "mcp":
            from rootproof.tools.server import serve  # the MCP library is only needed here

            here = Path(__file__).parents[2]
            repository = Path(os.environ.get("ROOTPROOF_REPO") or here)
            switches = ShopLabSwitches(repository / "shoplab/bugs")
            testbed = Testbed(
                JOURNEYS, ShopLabEnvironment(), PlaywrightBrowser(), switches=switches
            )
            observe = Observability(
                TempoLoki(), wait_s=float(os.environ.get("ROOTPROOF_TRACE_WAIT_S") or 10)
            )
            code = ShopLabCode(repository)
            limits = Limits.from_env(os.environ)
            gate = Gate(store, mask, limits, testbed=testbed, observe=observe, code=code)
            serve(gate)
        elif args.command == "scenario":
            flags = getattr(args, "flag", None) or []
            stopped = getattr(args, "stop", None) or []
            if args.action == "set" and not flags and not stopped:
                print("rootproof: give a --flag or a --stop", file=sys.stderr)
                return 2
            if not all(re.fullmatch(r"B\d{3}", flag) for flag in flags):
                print("rootproof: a flag is B and three digits", file=sys.stderr)
                return 2
            if not set(stopped) <= set(STOPPABLE):
                print(f"rootproof: can stop only {', '.join(STOPPABLE)}", file=sys.stderr)
                return 2
            store.set_scenario(sorted(set(flags)), sorted(set(stopped)))
            print("scenario set" if flags or stopped else "scenario cleared")  # never which
        elif args.command == "report":
            written = store.report(args.case_id)
            if written is None:
                print("rootproof: no report for that case", file=sys.stderr)
                return 1
            print(json.dumps(written, indent=2))
        elif args.action == "new":
            print(store.create_case("cli", args.text, args.claimed_id, args.reporter))
        else:
            stopped = store.stop(args.case_id)
            for case_id in stopped:
                store.record_event(case_id, None, "case stop", "{}", None, 0, kind="person")
            print(f"stopped {len(stopped)}")
            if args.case_id and not stopped:
                return 1
    except (StoreFailure, ValueError) as failure:
        print(f"rootproof: {failure}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "journey":
        return _journeys(args)
    if args.command == "migrate":
        return _migrate()
    if args.command in ("mcp", "case", "scenario", "report"):
        return _cases(args)
    environment = ShopLabEnvironment()
    try:
        if args.command == "reset":
            with environment.run(wait_s=args.wait) as run:
                run.reset()
            print("reset done")
        else:
            for part, digest in environment.fingerprint().items():
                print(f"{part:20} {digest[:16]}")
    except EnvironmentFailure as failure:
        print(f"rootproof: {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
