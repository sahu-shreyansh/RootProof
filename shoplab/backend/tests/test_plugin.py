"""The Claude Code plugin: each agent has only its own tools, and no file gives a bug away."""

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from rootproof.core.cases.base import ERROR_CODES
from rootproof.core.cases.tools import ROLES, TOOLS

ROOT = Path(__file__).parents[3]
PLUGIN = ROOT / "plugins/claude-code"
SKILL = PLUGIN / "skills/investigate/SKILL.md"
AGENTS = ("evidence", "reproducer", "skeptic")
PREFIX = "mcp__plugin_rootproof_rootproof__"


@pytest.fixture(autouse=True)
def clean_state():
    """These tests read files."""


def parts(path: Path) -> tuple[dict, str]:
    _, head, body = path.read_text().split("---\n", 2)
    return yaml.safe_load(head), body


def agent(name: str) -> tuple[dict, str]:
    return parts(PLUGIN / f"agents/{name}.md")


def designed(title: str) -> set[str]:
    """The tools that the design's table gives an agent, as far as they are built."""
    design = (ROOT / "docs/design/v1.md").read_text()
    row = re.search(rf"^\| {title} \| .+? \| (.+) \|$", design, re.MULTILINE)[1]
    return set(re.findall(r"`(\w+)`", row)) & set(TOOLS)


@pytest.mark.parametrize(
    ("name", "title"),
    [("evidence", "Evidence agent"), ("reproducer", "Reproducer"), ("skeptic", "Skeptic")],
)
def test_an_agent_has_the_tools_the_design_gives_it_and_no_other(name, title):
    head, body = agent(name)
    tools = head["tools"].split(", ")

    assert set(tools) == {PREFIX + tool for tool in designed(title)} and len(tools) > 3
    # No server of its own, so that its calls reach the session that is bound to the case, and
    # nothing that widens what it can do.
    assert set(head) == {"name", "description", "tools", "omitClaudeMd"}
    assert head["name"] == name and head["omitClaudeMd"] is True
    assert name in ROLES and f'`agent_role` "{name}"' in body
    assert all(code in body for code in ("stopped", "not_bound", "budget_exhausted"))


def test_there_are_three_agent_files_and_one_skill():
    files = {str(path.relative_to(PLUGIN)) for path in PLUGIN.rglob("*") if path.is_file()}
    assert files == {
        ".claude-plugin/plugin.json",
        ".mcp.json",
        "skills/investigate/SKILL.md",
        *(f"agents/{name}.md" for name in AGENTS),
    }


def test_the_skill_runs_in_the_users_session_and_starts_only_these_agents():
    head, body = parts(SKILL)

    assert "context" not in head and "agent" not in head  # either would fork
    started = re.findall(r"Agent\((.+?)\)", head["allowed-tools"])
    assert started == [f"rootproof:{name}" for name in AGENTS]
    assert all(f"`rootproof:{name}`" in body for name in AGENTS)
    assert {"Bash", "Read", "Edit", "Write", "WebFetch"} <= set(
        head["disallowed-tools"].split(", ")
    )
    assert all(f'"{role}"' in body for role in ("lead", "single"))
    mentioned = set(re.findall(r"`(\w+_\w+)`", body))
    assert mentioned & set(TOOLS) >= {"case_create", "case_open", "cause_verify", "case_finish"}
    unknown = mentioned - set(TOOLS) - set(ERROR_CODES)
    assert unknown <= {"skill_version", "agent_role", "evidence_ids", "could_not_test", "ruled_out"}


def test_the_skill_passes_the_plugins_version():
    version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["version"]
    assert re.findall(r'`skill_version` "(.+?)"', parts(SKILL)[1]) == [version]
    assert re.fullmatch(TOOLS["case_open"].inputs["skill_version"]["pattern"], version)


def test_the_skeptic_is_told_the_claim_and_not_the_reasoning():
    tools = agent("skeptic")[0]["tools"]
    # Both show the lead's alternatives and its summary of the case.
    assert "case_get" not in tools and "case_open" not in tools
    (step,) = re.findall(r"^5\. (.+?)^6\. ", parts(SKILL)[1], re.MULTILINE | re.DOTALL)
    step = " ".join(step.split())
    assert "the hypothesis ID, its statement and suspect as you recorded them" in step
    assert "Nothing else: not your reasoning, your alternatives" in step


def test_the_server_is_this_repositorys_and_its_password_is_not_in_the_file():
    server = json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]
    assert set(server) == {"rootproof"}  # the tools' names depend on it
    assert server["rootproof"]["env"]["ROOTPROOF_DATABASE_URL"] == "${ROOTPROOF_DATABASE_URL}"
    assert server["rootproof"]["args"][-2:] == ["rootproof", "mcp"]


def test_no_file_hints_at_a_planted_bug():
    text = "\n".join(path.read_text() for path in PLUGIN.rglob("*") if path.is_file()).lower()
    told = {"shoplab", "flag", "scenario", "worker", "planted", "switch"}
    for record in (ROOT / "shoplab/bugs").glob("*.yaml"):
        bug = yaml.safe_load(record.read_text())
        told |= {bug["id"], str(bug["trigger"]["params"])}
        for target in [bug["root_cause"], *bug["switch"]["targets"]]:
            told |= {target[key] for key in ("file", "function", "service") if key in target}
        told |= {str(v) for v in bug["trigger"]["params"].values() if str(v) != "succeed"}
    for word in told:
        assert not re.search(rf"\b{re.escape(word.lower())}\b", text), word


def test_the_runners_complaints_say_only_what_a_customer_would_see():
    spec = importlib.util.spec_from_file_location("agent_runs", ROOT / "scripts/agent_runs.py")
    runs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runs)

    records = {path.stem for path in (ROOT / "shoplab/bugs").glob("*.yaml")}
    assert set(runs.COMPLAINTS) == records | {runs.CLEAN}
    for case in records:
        record = runs.record_of(case)
        text = runs.COMPLAINTS[case].lower()
        for value in record["trigger"]["params"].values():
            assert not re.search(rf"\b{re.escape(str(value))}\b", text), case
        assert all(runs.matches(suspect, record) for suspect in record["switch"]["targets"])
        assert not runs.matches({"file": "elsewhere.py", "function": "other"}, record)
        assert not runs.matches(None, record)
