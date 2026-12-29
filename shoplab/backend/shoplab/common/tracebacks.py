"""Tracebacks for logs and spans: file and function, with no source text and no line numbers.

An investigating agent reads these, and a printed source line can show it a flag check.
"""

import re
import traceback
from pathlib import Path

# Frames of the flag reader are left out altogether.
_HIDDEN = str(Path(__file__).with_name("flags.py"))

_HEADER = "Traceback (most recent call last):"
_CAUSED = "The above exception was the direct cause of the following exception:"
_DURING = "During handling of the above exception, another exception occurred:"
_FRAME = re.compile(r'^[ |+-]*File "(.+)", line \d+, in (.+)$')


def from_exception(error: BaseException) -> str:
    """The traceback of an exception, with its causes."""
    return "\n".join(_describe(error, set()))


def _describe(error: BaseException, seen: set[int]) -> list[str]:
    seen.add(id(error))
    lines: list[str] = []
    cause = error.__cause__
    if cause is None and not error.__suppress_context__:
        cause = error.__context__
    if cause is not None and id(cause) not in seen:
        lines += [*_describe(cause, seen), _CAUSED if error.__cause__ else _DURING]
    lines.append(_HEADER)
    for frame, _ in traceback.walk_tb(error.__traceback__):
        code = frame.f_code
        if code.co_filename != _HIDDEN:
            lines.append(f"  {code.co_filename}, in {code.co_name}")
    lines.append(f"{type(error).__name__}: {clean(str(error))}")
    return lines


def clean(text: str) -> str:
    """Clean a traceback that someone else already formatted into a string.

    Text before the first traceback is kept, and so is text with none in it. Cleaning twice
    changes nothing, which matters because every log handler cleans the same record.
    """
    before, header, rest = text.partition(_HEADER)
    if not any(_FRAME.match(line) for line in rest.splitlines()):
        return text
    kept: list[str] = []
    after_frame = False
    for line in (header + rest).splitlines():
        if match := _FRAME.match(line):
            path, function = match.groups()
            if path != _HIDDEN:
                kept.append(f"  {path}, in {function}")
            after_frame = True
        elif line in (_HEADER, _CAUSED, _DURING):
            kept.append(line)
            after_frame = False
        elif after_frame and line and not line.startswith(" "):
            kept.append(line)  # "ErrorType: message", which follows the last frame
            after_frame = False
    return before + "\n".join(kept)
