"""`make journeys`, and what the stack does and doesn't run."""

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


def test_the_journeys_build_the_browser_image_and_start_no_browser(tmp_path):
    env = stand_ins(tmp_path, "exit 0")
    subprocess.run(["make", "journeys"], cwd=ROOT, env=env, check=True, capture_output=True)

    made = calls(tmp_path)
    assert made[0].startswith("docker build ")
    assert made[0].endswith("-t rootproof-browser:1.66.1 -f infra/browser.Dockerfile infra")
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


def test_no_browser_is_left_running_in_the_stack():
    """Each run starts its own, so there is none for anything to share."""
    assert "browser" not in services()
    assert all("playwright" not in s.get("image", "") for s in services().values())
