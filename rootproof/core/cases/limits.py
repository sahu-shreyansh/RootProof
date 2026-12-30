"""What one case may use. A case keeps the limits it was first opened with."""

from collections.abc import Mapping
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Limits:
    tool_calls: int = 60
    minutes: float = 10.0
    browser_steps: int = 25
    verify_attempts: int = 3

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Limits":
        """``ROOTPROOF_MAX_TOOL_CALLS`` and so on. Raises ValueError for one that isn't above 0."""
        given = {}
        for field in fields(cls):
            name = f"ROOTPROOF_MAX_{field.name.upper()}"
            if value := env.get(name):
                try:
                    number = type(field.default)(value)
                except ValueError:
                    number = 0
                if not number > 0:
                    raise ValueError(f"{name} must be a number above 0")
                given[field.name] = number
        return cls(**given)
