"""ShopLab's cause switches, and the suspects that find each one: the bug flags, whose cause is on
while the flag is on, and the services, whose cause is on while the service is stopped.

The bug records hold the answers, so only the server reads them.
"""

from collections.abc import Mapping
from pathlib import Path

import yaml

from rootproof.connectors.test_environment import Scenario


class ShopLabSwitches:
    def __init__(self, records: Path) -> None:
        self.records = records

    def without(self, suspect: Mapping[str, str], scenario: Scenario) -> Scenario | None:
        flags, services = set(), set()
        for path in sorted(self.records.glob("*.yaml")):
            record = yaml.safe_load(path.read_text(encoding="utf-8"))
            # Exactly one of the listed targets: a caller of the function, say, finds nothing.
            if dict(suspect) in record["switch"]["targets"]:
                if record["kind"] == "flag":
                    flags.add(record["switch"]["flag"])
                else:
                    services.add(record["switch"]["service"])
        if not flags and not services:
            return None
        return Scenario(scenario.flags - flags, scenario.stopped - services)  # never adds one
