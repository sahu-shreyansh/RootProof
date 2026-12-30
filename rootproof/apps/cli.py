"""The `rootproof` command: what a person does outside the agent."""

import argparse
import sys

from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.connectors.test_environment import EnvironmentFailure


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rootproof")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset", help="put the test environment back to its starting data")
    reset.add_argument("--wait", type=float, default=180, help="seconds to wait for another run")
    commands.add_parser("fingerprint", help="print a digest of each part that a reset puts back")
    args = parser.parse_args(argv)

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
