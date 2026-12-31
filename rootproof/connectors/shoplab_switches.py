"""ShopLab's cause switches: the bug flags, and the suspects that find each one.

The bug records hold the answers, so only the server reads them. Services that can be stopped
have no switch yet, because a reset does not stop any.
"""

from collections.abc import Mapping
from pathlib import Path

import yaml

from rootproof.connectors.test_environment import Scenario


class ShopLabSwitches:
    def __init__(self, records: Path) -> None:
        self.records = records

    def without(self, suspect: Mapping[str, str], scenario: Scenario) -> Scenario | None:
        flags = set()
        for path in sorted(self.records.glob("*.yaml")):
            record = yaml.safe_load(path.read_text(encoding="utf-8"))
            # Exactly one of the listed targets: a caller of the function, say, finds nothing.
            if record["kind"] == "flag" and dict(suspect) in record["switch"]["targets"]:
                flags.add(record["switch"]["flag"])
        if not flags:
            return None
        return Scenario(scenario.flags - flags, scenario.stopped)  # never adds one
