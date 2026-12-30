"""`make journeys` leaves no browser container behind, with stand-ins for docker and uv."""

import os
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).parents[3]
REMOVE = "docker rm -f rootproof-browser"


def stand_ins(tmp_path: Path, uv: str) -> dict[str, str]:
    """A PATH where docker and uv only write down how they were called."""
    log = f'echo "$(basename "$0") $*" >> {tmp_path}/calls'
    scripts = {
        "docker": f'{log}\nif [ "$1" = logs ]; then echo Listening; fi',
        "uv": f"{log}\n{uv}",
    }
    for name, body in scripts.items():
        script = tmp_path / name
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
    return os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}", "MAKEFLAGS": ""}


def calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "calls"
    return log.read_text().splitlines() if log.exists() else []


def test_a_leftover_browser_is_removed_first_and_the_browser_afterwards(tmp_path):
    env = stand_ins(tmp_path, "exit 0")
    subprocess.run(["make", "journeys"], cwd=ROOT, env=env, check=True, capture_output=True)

    made = calls(tmp_path)
    assert made[0] == REMOVE
    assert made[1].startswith("docker run")
    assert made[-1] == REMOVE


def test_a_failing_run_fails_the_command_and_removes_the_browser(tmp_path):
    env = stand_ins(tmp_path, "exit 1")
    done = subprocess.run(["make", "journeys"], cwd=ROOT, env=env, capture_output=True)

    assert done.returncode != 0
    assert calls(tmp_path)[-1] == REMOVE


def test_an_interrupted_run_removes_the_browser(tmp_path):
    env = stand_ins(tmp_path, "sleep 60")
    process = subprocess.Popen(
        ["make", "journeys"],
        cwd=ROOT,
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while not any(call.startswith("uv ") for call in calls(tmp_path)):
            assert time.monotonic() < deadline, "the run never started"
            time.sleep(0.1)
        os.killpg(process.pid, signal.SIGINT)  # as Ctrl-C does
        assert process.wait(timeout=20) != 0
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
    assert calls(tmp_path)[-1] == REMOVE
