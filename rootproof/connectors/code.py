"""The code of the system under investigation, as far as an agent may see it."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Function:
    file: str
    function: str  # a method is written Class.method
    source: str  # without line numbers, and with nothing in it that gives an answer
    searchable: str  # what a word is looked for in: the source without what was replaced
    routes: tuple[str, ...] = ()  # "POST /orders"


class Code(Protocol):
    def functions(self) -> list[Function]:
        """Every function that may be shown. Nothing else of the code can be asked for."""

    def last_commit(self, function: Function) -> dict[str, str] | None:
        """The ID and date of the last commit that changed it. Never the message."""
