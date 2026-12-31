"""ShopLab's code, read from this repository.

For development only: the flag branches can be seen, so no benchmark result may come from it.
The shop's code with the branches taken out is a later task (see the design).

Nothing here opens a path that an agent gave. The files are listed from the folders below, and a
question is matched against that list. Commit messages are never passed on: this repository's
history says where the bugs are.
"""

import ast
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from rootproof.connectors.code import Function

# What is shown. Everything else is left out: the flag service and its client, the bug records,
# the tests, the documents and the configuration.
_FOLDERS = {
    "shoplab/backend/shoplab/api": (".py",),
    "shoplab/backend/shoplab/common": (".py",),
    "shoplab/backend/shoplab/payments": (".py",),
    "shoplab/backend/shoplab/worker": (".py",),
    "shoplab/frontend/app": (".ts", ".tsx"),
    "shoplab/frontend/components": (".ts", ".tsx"),
    "shoplab/frontend/lib": (".ts", ".tsx"),
}
_LEFT_OUT = {
    "shoplab/backend/shoplab/common/flags.py",
    "shoplab/backend/shoplab/common/settings.py",
    "shoplab/frontend/lib/flags.ts",
}

# A check of a switch, and any flag ID left over, are taken out of what is shown.
_SWITCH = re.compile(r"(?:await\s+)?(?:flags\.is_on|\bisOn)\([^()]*\)")
_REPLACED = "…"
_FLAG_ID = re.compile(r"\bB\d{3}\b")
_DECLARED = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\s+(\w+)|const\s+(\w+)\s*=)"
)


def _clean(source: str) -> tuple[str, str]:
    """What is shown, and what is searched. A line that held a check is searched for nothing,
    so that no search can list the places where there is one."""
    marked = _FLAG_ID.sub(_REPLACED, _SWITCH.sub(_REPLACED, source))
    searched = "\n".join(line for line in marked.splitlines() if _REPLACED not in line)
    return marked, searched


def _routes(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[str, ...]:
    found = []
    for decorator in node.decorator_list:
        match decorator:
            case ast.Call(
                func=ast.Attribute(attr="get" | "post" | "put" | "delete" | "patch" as method),
                args=[ast.Constant(value=str(path)), *_],
            ):
                found.append(f"{method.upper()} {path}")
    return tuple(found)


def _python(file: str, text: str) -> list[tuple[Function, int, int]]:
    lines = text.splitlines()
    found = []

    def visit(body: list, prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, f"{prefix}{node.name}.")
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                source, searched = _clean("\n".join(lines[first - 1 : node.end_lineno]))
                function = Function(file, prefix + node.name, source, searched, _routes(node))
                found.append((function, first, node.end_lineno))

    visit(ast.parse(text).body, "")
    return found


def _typescript(file: str, text: str) -> list[tuple[Function, int, int]]:
    """Top-level declarations. Formatted code closes each one at the start of a line."""
    lines = text.splitlines()
    found = []
    for first, line in enumerate(lines):
        declared = _DECLARED.match(line)
        if not declared:
            continue
        last = first
        if not line.endswith(";"):
            closing = (i for i in range(first + 1, len(lines)) if lines[i][:1] in ("}", ")"))
            last = next(
                (i for i in closing if not lines[i].endswith("{")),
                len(lines) - 1,
            )
        source, searched = _clean("\n".join(lines[first : last + 1]))
        name = declared[1] or declared[2]
        found.append((Function(file, name, source, searched), first + 1, last + 1))
    return found


class ShopLabCode:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._lines: dict[tuple[str, str], tuple[int, int]] = {}

    def _files(self) -> list[tuple[str, Path]]:
        found = []
        for folder, suffixes in _FOLDERS.items():
            top = self.root / folder
            for path in sorted(top.rglob("*")):
                name = path.relative_to(self.root).as_posix()
                if path.suffix not in suffixes or name in _LEFT_OUT or ".test." in path.name:
                    continue
                # A link, or anything reached through one, could lead anywhere.
                if path.resolve() != path or not path.is_file():
                    continue
                found.append((name, path))
        return found

    def functions(self) -> list[Function]:
        found = []
        for name, path in self._files():
            text = path.read_text(encoding="utf-8")
            read = _python if path.suffix == ".py" else _typescript
            for function, first, last in read(name, text):
                self._lines[name, function.function] = (first, last)
                found.append(function)
        return found

    def last_commit(self, function: Function) -> dict[str, str] | None:
        first, last = self._lines[function.file, function.function]
        command = ["git", "-C", str(self.root), "blame", "--line-porcelain"]
        command += ["-L", f"{first},{last}", "--", function.file]
        try:
            ran = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        commits, current = [], None
        for line in ran.stdout.splitlines():
            if header := re.match(r"^([0-9a-f]{40}) \d+ \d+", line):
                current = header[1]
            elif line.startswith("committer-time ") and set(current) != {"0"}:
                commits.append((int(line.split()[1]), current))
        if not commits:
            return None
        when, commit = max(commits)
        return {"id": commit, "date": datetime.fromtimestamp(when, UTC).date().isoformat()}
