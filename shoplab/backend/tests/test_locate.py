"""`repo_locate`: what of the code can be seen, on a made-up repository and on this one."""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from test_mcp import (  # noqa: F401  (the fixtures)
    HYPOTHESIS,
    MASK,
    admin,
    call,
    clean_state,
    column,
    database,
    refused,
    store,
)

from rootproof.connectors.git_code import ShopLabCode
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits

ROOT = Path(__file__).parents[3]
API = "shoplab/backend/shoplab/api"
ORDERS = f"{API}/orders.py"

SHOWN = """from shoplab.common import flags


@router.post("/orders", status_code=201)
def checkout(body):
    if flags.is_on("B999"):
        total = 0
    else:
        total = 1
    return total


@router.get("/orders/{order_id}")
def get_order(order_id):
    return order_id


class Cart:
    def price(self):
        return 1
"""
PAGE = """export default async function CheckoutPage() {
  if (await isOn("B999")) {
    return 1;
  }
  return 2;
}

const later = () => 3;
"""
HIDDEN = {
    "shoplab/bugs/B999.yaml": "title: SECRET_ANSWER",
    "shoplab/backend/shoplab/flags/registry.py": "def secret_registry():\n    'SECRET_ANSWER'",
    "shoplab/backend/shoplab/common/flags.py": "def is_on(flag):\n    'SECRET_ANSWER'",
    "shoplab/backend/shoplab/common/settings.py": "def flag_url():\n    'SECRET_ANSWER'",
    "shoplab/backend/tests/test_orders.py": "def test_secret():\n    'SECRET_ANSWER'",
    "shoplab/frontend/lib/flags.ts": "export function isOn() {\n  return 'SECRET_ANSWER';\n}",
    "shoplab/frontend/lib/money.test.ts": "function secretTest() {\n  return 'SECRET_ANSWER';\n}",
    "shoplab/frontend/e2e/bugs.spec.ts": "function secretE2e() {\n  return 'SECRET_ANSWER';\n}",
    "docs/spec.md": "SECRET_ANSWER",
    "scripts/answers.py": "def answers():\n    'SECRET_ANSWER'",
}


def git(root: Path, *args: str) -> None:
    env = os.environ | {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.test",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.test",
    }
    subprocess.run(["git", "-C", root, *args], check=True, env=env, capture_output=True)


def write(root: Path, name: str, content: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    write(root, ORDERS, SHOWN)
    write(root, "shoplab/frontend/app/checkout/page.tsx", PAGE)
    for name, content in HIDDEN.items():
        write(root, name, content)
    # Links that lead out of what may be seen.
    (root / API / "linked.py").symlink_to(root / "shoplab/backend/shoplab/flags/registry.py")
    (root / API / "folder").symlink_to(root / "shoplab/backend/shoplab/flags")
    outside = write(tmp_path, "outside/out.py", "def outside():\n    'SECRET_ANSWER'")
    (root / "shoplab/backend/shoplab/worker").symlink_to(outside.parent)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "Plant B999: SECRET_ANSWER is the bug")
    return root


def session(store, root: Path) -> Gate:
    gate = Gate(store, MASK, Limits(), code=ShopLabCode(root))
    call(gate, "case_create", text="It broke")
    call(gate, "case_set_hypothesis", **HYPOTHESIS)
    return gate


def names(result: dict) -> list[str]:
    return [match["function"] for match in result["matches"]]


@pytest.mark.parametrize(
    ("given", "wanted"),
    [
        ({"file": ORDERS, "function": "checkout"}, ["checkout"]),
        ({"file": ORDERS, "function": "Cart.price"}, ["Cart.price"]),
        ({"route": "POST /orders"}, ["checkout"]),
        ({"route": "/api/orders"}, ["checkout"]),
        ({"route": "GET /api/orders/o_123?x=1"}, ["get_order"]),
        ({"word": "checkout"}, ["checkout", "CheckoutPage"]),
    ],
)
def test_code_is_found_by_function_route_or_word(store, repo, given, wanted):
    assert names(call(session(store, repo), "repo_locate", **given)) == wanted


def test_a_match_is_evidence_with_its_last_commit_and_no_line_numbers(store, admin, repo):
    gate = session(store, repo)

    result = call(gate, "repo_locate", file=ORDERS, function="checkout")

    [match] = result["matches"]
    assert set(match) == {"evidence_id", "file", "function", "commit", "untrusted"}
    assert set(match["commit"]) == {"id", "date"} and len(match["commit"]["id"]) == 40
    assert match["untrusted"]["source"].startswith('@router.post("/orders"')
    assert column(admin, "SELECT type FROM evidence") == ["code"]
    assert result["evidence_ids"] == [match["evidence_id"]]


@pytest.mark.parametrize(
    "given",
    [
        {"file": f"{API}/linked.py", "function": "secret_registry"},
        {"file": f"{API}/folder/registry.py", "function": "secret_registry"},
        {"file": f"{API}/../flags/registry.py", "function": "secret_registry"},
        {"file": f"{API}/../common/flags.py", "function": "is_on"},
        {"file": "shoplab/backend/shoplab/flags/registry.py", "function": "secret_registry"},
        {"file": "shoplab/backend/shoplab/worker/out.py", "function": "outside"},
        {"file": "scripts/answers.py", "function": "answers"},
        {"file": "/etc/passwd", "function": "root"},
        {"file": "docs/spec.md", "function": "checkout"},
        {"word": "SECRET"},
        {"word": "secret_answer"},
        {"word": "B999"},
        {"word": "is_on"},
        {"word": "Plant"},
        {"route": "../flags"},
    ],
)
def test_what_may_not_be_seen_is_not_found(store, admin, repo, given):
    gate = session(store, repo)

    assert refused(gate, "repo_locate", **given) == "not_found"
    assert column(admin, "SELECT count(*) FROM evidence") == [0]


def test_no_flag_check_id_or_commit_message_is_ever_shown(store, repo):
    gate = session(store, repo)

    seen = [call(gate, "repo_locate", word=word) for word in ("return", "def", "function")]

    text = json.dumps(seen)
    assert "if \\u2026" in text and "switch" not in text  # as JSON writes …
    assert not re.search(r"B999|is_on|isOn\(|SECRET|Plant", text)


@pytest.mark.parametrize(
    "given",
    [{}, {"file": ORDERS}, {"function": "checkout"}, {"route": "/orders", "word": "x"}],
)
def test_one_way_of_asking_at_a_time(store, repo, given):
    assert refused(session(store, repo), "repo_locate", **given) == "invalid"


def test_at_most_10_matches_and_it_says_so(store, repo):
    many = "\n\n".join(f"def made_{n}():\n    return {n}" for n in range(12))
    write(repo, f"{API}/many.py", many)

    result = call(session(store, repo), "repo_locate", word="made_")

    assert len(result["matches"]) == 10 and result["cut"] is True
    assert result["matches"][0]["commit"] is None  # not committed yet


def test_nothing_shown_of_this_repository_gives_an_answer():
    functions = ShopLabCode(ROOT).functions()

    assert {f.file.split("/")[1] for f in functions} == {"backend", "frontend"}
    assert not [f for f in functions if "/flags" in f.file or "/tests/" in f.file]
    for function in functions:
        assert not re.search(r"B\d{3}|is_on|isOn|8002|FLAGS", function.source), function


@pytest.mark.parametrize(
    "word", ["switch", "<switch>", "…", "if :", "if …", "if (<", "if (…", "if ()"]
)
@pytest.mark.parametrize("where", ["made-up", "this-repository"])
def test_the_replaced_checks_cannot_be_searched_for(store, repo, word, where):
    gate = session(store, repo if where == "made-up" else ROOT)

    assert refused(gate, "repo_locate", word=word) == "not_found"


def test_a_replaced_check_is_shown_as_neutral_text(store, repo):
    [match] = call(session(store, repo), "repo_locate", route="POST /orders")["matches"]

    assert "if …:" in match["untrusted"]["source"]
    assert "switch" not in match["untrusted"]["source"]
