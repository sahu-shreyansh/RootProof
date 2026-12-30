"""The `rootproof` command: what a person does outside the agent."""

import argparse
import json
import os
import sys
from dataclasses import asdict

from rootproof.connectors import postgres
from rootproof.connectors.playwright_browser import PlaywrightBrowser
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import EnvironmentFailure
from rootproof.core.reproduce.assertions import Assertion
from rootproof.core.reproduce.runner import run_journey
from rootproof.journeys.shoplab import JOURNEYS

PARAMS = ("account", "product", "quantity", "coupon", "payment")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rootproof")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset", help="put the test environment back to its starting data")
    reset.add_argument("--wait", type=float, default=180, help="seconds to wait for another run")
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
            journey.values(params)
            if assertion:
                journey.takes(assertion)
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "journey":
        return _journeys(args)
    if args.command == "migrate":
        return _migrate()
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
