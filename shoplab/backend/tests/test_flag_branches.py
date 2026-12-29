"""Every flag read has one fixed shape, so that a script can strip the branch.

    if flags.is_on("B999"):
        ...  # one whole path
    else:
        ...  # the other whole path

The TypeScript shape is checked by shoplab/frontend/checks/.
"""

import ast
import re
from pathlib import Path

import pytest
from shoplab.flags.registry import FLAGS

SHOPLAB = Path(__file__).parents[2]
BACKEND = SHOPLAB / "backend/shoplab"
FRONTEND = SHOPLAB / "frontend"
# The flag reader and the flag service are not shop code.
NOT_SHOP_CODE = {BACKEND / "common/flags.py", *(BACKEND / "flags").glob("*.py")}
# B000 checks the wiring and is not a bug, but it is read like one.
ALWAYS_PLANTED = "B000"


def flag_reads(source: str) -> list[str]:
    """The IDs a module reads. Fails if a read doesn't have the fixed shape."""
    tree = ast.parse(source)
    lines = source.splitlines()
    ids, shaped = [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "shoplab.common.flags":
            raise AssertionError("import the flags module, not its functions")
        if not (isinstance(node, ast.If) and _is_read(node.test)):
            continue
        assert not lines[node.lineno - 1].lstrip().startswith("elif"), "a flag read in an elif"
        assert node.orelse, "a flag branch without an else"
        first = node.orelse[0]
        assert not (isinstance(first, ast.If) and first.col_offset == node.col_offset), "an elif"
        ids.append(node.test.args[0].value)
        shaped.add(node.test.func)
    for node in ast.walk(tree):
        if _name(node) == "is_on":
            assert node in shaped, f"line {node.lineno}: a flag read that is not a plain if"
    return ids


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _is_read(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Call)
        and _name(node.func) == "is_on"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
    )


def test_each_planted_flag_is_read_in_exactly_one_place():
    read = []
    for path in sorted(BACKEND.rglob("*.py")):
        if path not in NOT_SHOP_CODE:
            read += flag_reads(path.read_text())
    for folder in ("app", "components", "lib"):
        for path in sorted((FRONTEND / folder).rglob("*.ts*")):
            if path != FRONTEND / "lib/flags.ts":
                read += re.findall(r'isOn\("(\w+)"\)', path.read_text())

    planted = {flag.id for flag in FLAGS.values() if flag.planted} | {ALWAYS_PLANTED}
    assert sorted(read) == sorted(planted)


def test_the_worker_reads_no_flag():
    for path in (BACKEND / "worker").rglob("*.py"):
        assert flag_reads(path.read_text()) == []


@pytest.mark.parametrize(
    "source",
    [
        'x = 1 if flags.is_on("B999") else 2',
        'if flags.is_on("B999"):\n    x = 1',
        'if not flags.is_on("B999"):\n    x = 1\nelse:\n    x = 2',
        'if flags.is_on("B999") and y:\n    x = 1\nelse:\n    x = 2',
        'if y:\n    pass\nelif flags.is_on("B999"):\n    x = 1\nelse:\n    x = 2',
        'if flags.is_on("B999"):\n    x = 1\nelif y:\n    x = 2',
        "if flags.is_on(name):\n    x = 1\nelse:\n    x = 2",
        "read = flags.is_on",
        "from shoplab.common.flags import is_on as on",
    ],
)
def test_other_shapes_are_refused(source):
    with pytest.raises(AssertionError):
        flag_reads(source)


def test_the_fixed_shape_is_accepted():
    source = 'if flags.is_on("B999"):\n    x = 1\nelse:\n    x = 2'
    assert flag_reads(source) == ["B999"]
