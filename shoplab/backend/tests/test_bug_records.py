"""Each planted bug has one record in shoplab/bugs/, and what it points at is really there."""

import ast
import copy
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from shoplab.flags.control import SERVICES
from shoplab.flags.registry import FLAGS

from rootproof.connectors.shoplab_environment import STOPPABLE

ROOT = Path(__file__).parents[3]
# B000 checks the wiring and is not a bug.
BUGS = sorted(flag.id for flag in FLAGS.values() if flag.planted and flag.id != "B000")

FIELDS = {
    "record": {
        "id",
        "kind",
        "title",
        "trigger",
        "visible_failure",
        "assertion",
        "root_cause",
        "switch",
        "correct_fix",
    },
    "trigger": {"journey", "params"},
    "root_cause": {"file", "function", "planted_in"},
    "switch": {"flag", "targets"},
    "target": {"file", "function"},
}
# The fields of each kind of assertion, and those it may leave out.
ASSERTIONS = {
    "order_status": ({"check", "expect", "fails_when"}, {"within_s"}),
    "order_created": ({"check"}, set()),
    "element_enabled": ({"check", "of"}, set()),
    "amount_equals": ({"check", "of", "fails_when"}, set()),
}


def load(bug: str) -> dict:
    return yaml.safe_load((ROOT / f"shoplab/bugs/{bug}.yaml").read_text())


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)


def body(file: str, function: str) -> str | None:
    """The source of a function, or None if the file has no function of that name."""
    path = ROOT / file
    if not path.is_file():
        return None
    source = path.read_text()
    if path.suffix == ".py":
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function:
                return ast.get_source_segment(source, node)
        return None
    # A top-level TypeScript function ends at the first closing brace at the start of a line.
    pattern = rf"^(?:export )?(?:default )?(?:async )?function {function}\b.*?^\}}"
    found = re.search(pattern, source, re.MULTILINE | re.DOTALL)
    return found.group() if found else None


def check(record: dict) -> None:
    assert set(record) == FIELDS["record"]
    for part in ("trigger", "root_cause", "switch"):
        assert set(record[part]) == FIELDS[part], part
    assert all(record[field] for field in FIELDS["record"])
    assert record["kind"] == "flag"

    required, optional = ASSERTIONS[record["assertion"]["check"]]
    assert required <= set(record["assertion"]) <= required | optional

    flag = record["switch"]["flag"]
    assert flag == record["id"]
    assert flag in FLAGS and FLAGS[flag].planted, "the flag is not planted"

    cause = record["root_cause"]
    targets = record["switch"]["targets"]
    for target in targets:
        assert set(target) == FIELDS["target"]
    for place in [cause, *targets]:
        assert body(place["file"], place["function"]), f"no {place['function']} in {place['file']}"
    assert {"file": cause["file"], "function": cause["function"]} in targets

    read = rf"""(?:is_on|isOn)\(["']{flag}["']\)"""
    assert re.search(read, body(cause["file"], cause["function"])), "the flag is not read there"

    commit = cause["planted_in"]
    assert re.fullmatch(r"[0-9a-f]{40}", commit), "not a full commit hash"
    assert git("merge-base", "--is-ancestor", commit, "HEAD").returncode == 0, "no such commit"
    assert git("log", "-1", "--format=%s", commit).stdout.strip() == f"Add {flag}"
    touched = git("diff-tree", "--no-commit-id", "--name-only", "-r", commit).stdout.split()
    assert cause["file"] in touched, "the commit did not touch the file"


def test_every_planted_bug_has_a_record():
    assert sorted(path.stem for path in (ROOT / "shoplab/bugs").glob("B*.yaml")) == BUGS


def test_the_record_of_the_stopped_service():
    assert [path.stem for path in (ROOT / "shoplab/bugs").glob("S*.yaml")] == ["S001"]
    record = load("S001")
    assert set(record) == FIELDS["record"] and all(record.values())
    assert (record["id"], record["kind"]) == ("S001", "service")
    required, optional = ASSERTIONS[record["assertion"]["check"]]
    assert required <= set(record["assertion"]) <= required | optional

    service = record["switch"]["service"]
    assert SERVICES == STOPPABLE == (service,)
    assert record["root_cause"] == {"service": service}
    compose = yaml.safe_load((ROOT / "shoplab/compose.yaml").read_text())["services"][service]
    assert compose["command"] == "python -m shoplab.flags.keeper worker shoplab.worker.main"
    # What the stack calls it, and what its telemetry does.
    named = re.search(r'telemetry\.setup\("(.+?)"\)', body_of_worker())[1]
    assert [{"service": service}, {"service": named}] == record["switch"]["targets"][:2]
    assert all(set(target) == {"service"} for target in record["switch"]["targets"])


def body_of_worker() -> str:
    return (ROOT / "shoplab/backend/shoplab/worker/main.py").read_text()


@pytest.mark.parametrize("bug", BUGS)
def test_record(bug):
    record = load(bug)
    assert record["id"] == bug
    check(record)


def test_the_frontend_bug_can_be_found_from_the_page_and_the_view():
    targets = load("B002")["switch"]["targets"]
    assert [t["function"] for t in targets] == ["CheckoutPage", "CheckoutView"]


# Each of these breaks one thing in a good record, to show that the check notices.
BROKEN = {
    "field-missing": lambda r: r.pop("correct_fix"),
    "field-empty": lambda r: r.update(visible_failure=""),
    "assertion-field-missing": lambda r: r["assertion"].pop("fails_when"),
    "flag-not-planted": lambda r: r["switch"].update(flag="B999") or r.update(id="B999"),
    "no-such-file": lambda r: r["root_cause"].update(file="shoplab/nothing.py"),
    "no-such-function": lambda r: r["root_cause"].update(function="nothing"),
    "no-such-target": lambda r: r["switch"]["targets"].append(
        {"file": r["root_cause"]["file"], "function": "nothing"}
    ),
    "flag-read-elsewhere": lambda r: (
        r["root_cause"].update(function="get_cart"),
        r["switch"].update(targets=[{"file": r["root_cause"]["file"], "function": "get_cart"}]),
    ),
    "short-hash": lambda r: r["root_cause"].update(planted_in=r["root_cause"]["planted_in"][:7]),
    "no-such-commit": lambda r: r["root_cause"].update(planted_in="0" * 40),
    "another-commit": lambda r: r["root_cause"].update(
        planted_in=load("B001")["root_cause"]["planted_in"]
    ),
}


@pytest.mark.parametrize("damage", BROKEN.values(), ids=BROKEN)
def test_a_broken_record_is_refused(damage):
    record = copy.deepcopy(load("B004"))
    check(record)
    damage(record)
    with pytest.raises((AssertionError, KeyError)):
        check(record)


def test_a_commit_that_did_not_touch_the_file_is_refused(monkeypatch):
    record = load("B004")
    real = git

    def nothing_touched(*args):
        result = real(*args)
        if args[0] == "diff-tree":
            result.stdout = ""
        return result

    monkeypatch.setitem(globals(), "git", nothing_touched)
    with pytest.raises(AssertionError, match="did not touch"):
        check(record)
