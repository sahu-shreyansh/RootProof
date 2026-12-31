"""The tool that finds code."""

import re
from collections.abc import Mapping
from typing import Any

from rootproof.connectors.code import Function
from rootproof.core.cases.base import CaseContext, Refused, Tool, check_not_stopped, filled

MAX_MATCHES = 10
MAX_SOURCE = 4000


def _validate(testbed: object, args: Mapping[str, Any]) -> str | None:
    if set(args) not in ({"file", "function"}, {"route"}, {"word"}):
        return "give file and function, or route, or word"
    return None


def _serves(function: Function, asked: str) -> bool:
    method, _, path = asked.rpartition(" ")
    path = path.split("?")[0].removeprefix("/api")
    for route in function.routes:
        its_method, its_path = route.split(" ")
        pattern = "".join(
            "[^/]+" if part.startswith("{") else re.escape(part)
            for part in re.split(r"(\{[^}]*\})", its_path)
        )
        if method.upper() in ("", its_method) and (path == its_path or re.fullmatch(pattern, path)):
            return True
    return False


def _find(functions: list[Function], args: Mapping[str, Any]) -> list[Function]:
    if "file" in args:
        wanted = (args["file"], args["function"])
        return [f for f in functions if (f.file, f.function) == wanted]
    if "route" in args:
        return [f for f in functions if _serves(f, args["route"].strip())]
    word = args["word"].lower()
    named = [f for f in functions if word in f.function.lower()]
    return named + [f for f in functions if f not in named and word in f.searchable.lower()]


def _locate(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    found = _find(case.code.functions(), args)
    if not found:
        raise Refused("not_found", "no code that may be shown matches that")
    matches = []
    for function in found[:MAX_MATCHES]:
        source = function.source
        if len(source) > MAX_SOURCE:
            source = source[:MAX_SOURCE] + " ... [cut]"
        matches.append((function, source, case.code.last_commit(function)))

    shown = []
    with case.store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        for function, source, commit in matches:
            evidence_id = locked.add_evidence(
                "code",
                summary=f"{function.function} in {function.file}",
                content={
                    "file": function.file,
                    "function": function.function,
                    "source": source,
                    "commit": commit,
                },
            )
            shown.append(
                {
                    "evidence_id": evidence_id,
                    "file": function.file,
                    "function": function.function,
                    "commit": commit,
                    "untrusted": {"source": source},
                }
            )
    ids = [match["evidence_id"] for match in shown]
    result = {"matches": shown, "evidence_ids": ids, "cut": len(found) > MAX_MATCHES}
    return result, ",".join(ids)


TOOLS = (
    Tool(
        "repo_locate",
        "The source of functions of the shop: by file and function, by route, or by a word. "
        "At most 10 matches.",
        _locate,
        inputs={
            "file": filled("Path in the repository", 300),
            "function": filled("Function, or Class.method", 200),
            "route": filled("Such as POST /orders", 200),
            "word": filled("Plain text to look for", 100),
        },
        states=frozenset({"investigating"}),
        validate=_validate,
    ),
)
