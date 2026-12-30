"""`make journeys` and the browser that test runs drive, which is part of the stack."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[3]


@pytest.fixture(autouse=True)
def clean_state():
    """These tests don't use the shop."""


def stand_ins(tmp_path: Path, uv: str) -> dict[str, str]:
    """A PATH where docker and uv only write down how they were called."""
    log = f'echo "$(basename "$0") $*" >> {tmp_path}/calls'
    for name, body in {"docker": log, "uv": f"{log}\n{uv}"}.items():
        script = tmp_path / name
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
    return os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}", "MAKEFLAGS": ""}


def calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls"
    return log.read_text().splitlines() if log.exists() else []


def test_the_journeys_use_the_stacks_browser_and_start_no_other(tmp_path):
    env = stand_ins(tmp_path, "exit 0")
    subprocess.run(["make", "journeys"], cwd=ROOT, env=env, check=True, capture_output=True)

    made = calls(tmp_path)
    assert made[0] == "docker compose up -d --wait browser"
    assert [call for call in made if call.startswith("docker ")] == made[:1]


def test_a_failing_run_fails_the_command(tmp_path):
    env = stand_ins(tmp_path, "exit 1")
    done = subprocess.run(["make", "journeys"], cwd=ROOT, env=env, capture_output=True)

    assert done.returncode != 0


def services() -> dict:
    found = {}
    for path in ("infra/compose.yaml", "shoplab/compose.yaml"):
        found |= yaml.safe_load((ROOT / path).read_text())["services"]
    return found


def test_the_browser_shares_no_network_with_anything_else():
    """It drives the shop through its caller, and must not reach the flag service by name."""
    networks = {name: set(s.get("networks", ["default"])) for name, s in services().items()}
    browser = networks.pop("browser")

    assert all(not browser & others for others in networks.values())


def test_the_browser_is_reachable_from_this_machine_only_and_matches_the_client():
    browser = services()["browser"]
    version = browser["image"].split(":v")[1].split("-")[0]

    assert browser["ports"] == ["127.0.0.1:3005:3005"]
    assert f"playwright@{version} " in browser["command"]
    assert f'"playwright=={version}"' in (ROOT / "pyproject.toml").read_text()
