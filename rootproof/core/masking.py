"""Masks personal data before it is stored or returned (V1-12).

Emails and phone numbers are found by pattern. Names and addresses are masked only where they
match a record the masker is given, such as the test accounts. IDs, amounts and times are left
as they are.
"""

import re
from collections.abc import Iterable
from typing import Any

# It starts only where a run of such characters starts, so long text takes no longer for it.
_EMAIL = re.compile(r"(?<![\w.%+-])[\w.%+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+")
# What the database cannot hold.
_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")
# A phone number starts where no word, number or ID is already running.
_PHONE = re.compile(
    r"(?<![\w.+-])(?:"
    r"\+\d{1,3}(?:[ .()-]{0,2}\d){7,12}"  # with a country code
    r"|(?:91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}"  # an Indian mobile number
    r"|(?:91[ -]?|0)?[6-9]\d{3}[ -]\d{3}[ -]\d{3}"  # the same, in groups of 4, 3 and 3
    r"|\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}"  # groups of 3, 3 and 4
    r"|0\d{2,4}[ -]\d{6,8}"  # a landline with its area code
    r")(?![\w-])"
)


def clean(value: str) -> str:
    """``value`` without NUL characters and lone surrogates."""
    return _UNSTORABLE.sub("", value)


def _any_of(patterns: list[str]) -> re.Pattern | None:
    if not patterns:
        return None
    longest_first = sorted(patterns, key=len, reverse=True)
    return re.compile(rf"(?<!\w)(?:{'|'.join(longest_first)})(?!\w)", re.IGNORECASE)


class Masker:
    def __init__(self, names: Iterable[str] = (), addresses: Iterable[str] = ()) -> None:
        wanted = set()
        for name in names:
            # The whole name, and each part of it that is long enough to be told apart.
            wanted |= {name, *(part for part in name.split() if len(part) >= 3)}
        self._names = _any_of([re.escape(name).replace("'", "['’]") for name in wanted])
        self._addresses = _any_of(
            [r"[\s,]+".join(map(re.escape, re.split(r"[\s,]+", a))) for a in addresses]
        )

    def __call__(self, value: Any) -> Any:
        """``value`` with every string in it masked, however deeply it is nested."""
        if isinstance(value, str):
            return self._text(value)
        if isinstance(value, dict):
            return {self(key): self(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self(item) for item in value]
        return value

    def _text(self, text: str) -> str:
        text = clean(text)
        text = _EMAIL.sub("[email]", text)
        text = _PHONE.sub("[phone]", text)
        if self._addresses:
            text = self._addresses.sub("[address]", text)
        if self._names:
            text = self._names.sub("[name]", text)
        return text
