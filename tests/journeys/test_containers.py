"""That a run's containers are removed, on real containers. Needs the stack and the image."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from playwright.sync_api import Error, sync_playwright

from rootproof.connectors import docker_sandbox
from rootproof.connectors.docker_sandbox import IMAGE, LABEL, DockerSandbox
from rootproof.connectors.playwright_browser import PlaywrightBrowser
from rootproof.connectors.shoplab_environment import ShopLabEnvironment
from rootproof.core.reproduce.runner import run_journey
from rootproof.journeys.shoplab import JOURNEYS


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def left() -> tuple[list[str], list[str]]:
    """The containers and networks of runs that still exist."""
    of_runs = ("--filter", f"label={LABEL}")
    return (
        docker("ps", "-a", "--format", "{{.Names}}", *of_runs).split(),
        docker("network", "ls", "--format", "{{.Name}}", *of_runs).split(),
    )


def test_two_runs_at_once_keep_out_of_each_others_way():
    sandbox = DockerSandbox()
    with sync_playwright() as playwright:

        def open_page(box):
            browser = playwright.chromium.connect(box.server, timeout=30_000)
            page = browser.new_context(base_url=box.app_url).new_page()
            assert page.goto("/").status == 200
            return page

        with sandbox.start() as first:
            page = open_page(first)
            with sandbox.start() as second:
                # Starting the second one cleaned up, and the first, just as young, is still here.
                open_page(second)
                assert len(left()[0]) == 4 and len(left()[1]) == 2
                assert page.goto("/").status == 200
            assert page.goto("/").status == 200
            assert len(left()[0]) == 2 and len(left()[1]) == 1
    assert left() == ([], [])


@pytest.fixture
def leftover():
    """A container and a network such as a run that never cleaned up would leave."""
    name = "rootproof-test-leftover"
    label = f"{LABEL}=leftover"
    docker("network", "create", "--internal", "--label", label, name)
    docker("create", "--label", label, "--name", name, "--network", name, IMAGE, "server")
    yield name
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "network", "rm", name], capture_output=True)


def test_the_cleanup_removes_a_real_leftover_once_it_is_old(leftover, monkeypatch):
    DockerSandbox()._sweep()
    assert left() == ([leftover], [leftover])

    monkeypatch.setattr(docker_sandbox, "LIFETIME_S", 0)
    DockerSandbox()._sweep()
    assert left() == ([], [])


def test_the_containers_go_after_a_run_that_passes_fails_or_runs_out_of_time():
    environment, browser = ShopLabEnvironment(), PlaywrightBrowser()
    passed = run_journey(JOURNEYS["search"], environment, browser)
    assert (passed.result, passed.reason) == ("pass", None)
    assert left() == ([], [])

    with pytest.raises(ZeroDivisionError), browser.session("desktop"):
        1 / 0  # noqa: B018
    assert left() == ([], [])

    late = run_journey(JOURNEYS["search"], environment, browser, limit_s=0.5)
    assert late.result == "error" and "took longer" in late.reason
    assert left() == ([], [])


def test_the_browser_that_runs_journeys_does_not_reach_this_machine():
    """Through the adapter itself, which could hand the browser this machine's localhost."""
    with PlaywrightBrowser().session("desktop") as session:
        assert session.page.goto("/").status == 200
        for port in (8002, 5433):
            with pytest.raises(Error, match="ERR_CONNECTION_REFUSED"):
                session.page.goto(f"http://localhost:{port}/")
            session.page = session.page.context.new_page()


HOLD = """
import time
from rootproof.connectors.docker_sandbox import DockerSandbox
with DockerSandbox().start():
    print("up", flush=True)
    time.sleep(300)
"""


@pytest.mark.parametrize("how", [signal.SIGKILL, signal.SIGTERM])
def test_the_containers_go_when_the_server_is_killed(how, tmp_path):
    (tmp_path / "hold.py").write_text(HOLD)
    server = subprocess.Popen(
        [sys.executable, str(tmp_path / "hold.py")],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).parents[2],
        env=os.environ,
    )
    try:
        assert server.stdout.readline() == "up\n"
        assert len(left()[0]) == 2
        server.send_signal(how)
        server.wait(timeout=10)
        deadline = time.monotonic() + 30
        while left()[0] and time.monotonic() < deadline:
            time.sleep(0.5)
        containers, networks = left()
        assert containers == []
    finally:
        server.kill()
        # The network stays until a later run's cleanup finds it old enough.
        for network in left()[1]:
            docker("network", "rm", network)
