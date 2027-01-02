"""How a run's containers are started and removed. A stand-in docker command records the calls;
tests/journeys/test_isolation.py checks what real containers can reach."""

import json
import os
import re
import traceback
from contextlib import contextmanager
from pathlib import Path

import pytest

from rootproof.connectors import docker_sandbox
from rootproof.connectors.browser import BrowserFailure
from rootproof.connectors.docker_sandbox import Box, DockerSandbox
from rootproof.connectors.playwright_browser import PlaywrightBrowser

# Writes down each call. What it answers is read from state.json beside it.
STAND_IN = """#!/usr/bin/env python3
import json, sys
from pathlib import Path

here = Path(__file__).parent
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]
with (here / "calls").open("a") as log:
    log.write(json.dumps(args) + "\\n")

def refuse(why):
    print(why, file=sys.stderr)
    sys.exit(1)

words = " ".join(args)
if any(words.startswith(refused) for refused in state["refuse"]):
    refuse("refused")
if args[0] == "version":
    print(state["version"])
elif args[0] == "info":
    print(json.dumps(state["now"]))
elif args[0] == "port":
    print("127.0.0.1:40000")
elif args[0] == "ps":
    print("\\n".join(state["containers"]))
elif args[:2] == ["network", "ls"]:
    print("\\n".join(state["networks"]))
elif "{{json .Created}}" in args:
    print(json.dumps((state["containers"] | state["networks"])[args[-1]]))
elif args[0] == "run":
    role = "server" if args[-1] == "server" else "relay"
    if role in state["dies"]:
        sys.exit(1)
    print("Listening on ws://[::]:3005/" if role == "server" else "ready", flush=True)
    given = sys.stdin.readline()
    with (here / "calls").open("a") as log:
        log.write(json.dumps(["given", role, given]) + "\\n")
    sys.stdin.read()
    with (here / "calls").open("a") as log:
        log.write(json.dumps(["ended", role]) + "\\n")
"""


@pytest.fixture(autouse=True)
def clean_state():
    """These tests don't use the shop."""


class Docker:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.state = {
            "version": "29.9.2",
            "now": "2027-01-02T12:00:00.123456789Z",
            "containers": {},
            "networks": {},
            "refuse": [],
            "dies": [],
        }
        self.save()

    def save(self, **changes) -> None:
        self.state |= changes
        (self.folder / "state.json").write_text(json.dumps(self.state))

    def calls(self) -> list[list[str]]:
        log = self.folder / "calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def made(self, *start: str) -> list[list[str]]:
        return [call for call in self.calls() if call[: len(start)] == list(start)]


@pytest.fixture
def docker(tmp_path, monkeypatch):
    script = tmp_path / "docker"
    script.write_text(STAND_IN)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    for name in ("ROOTPROOF_SHOP_NETWORK", "ROOTPROOF_SHOP_TARGET"):
        monkeypatch.delenv(name, raising=False)
    return Docker(tmp_path)


def options(call: list[str], name: str) -> list[str]:
    return [call[i + 1] for i, word in enumerate(call[:-1]) if word == name]


def test_a_run_has_an_isolated_network_and_two_locked_down_containers(docker):
    with DockerSandbox().start() as box:
        assert box.server.startswith("ws://127.0.0.1:40000/")
        assert box.app_url == "http://shop-relay:3000"

    [network] = docker.made("network", "create")
    assert "--internal" in network and "--ipv6=false" in network
    assert options(network, "-o") == ["com.docker.network.bridge.gateway_mode_ipv4=isolated"]
    name = network[-1]

    server, relay = docker.made("run")
    for call in (server, relay):
        assert {"-i", "--rm", "--init"} <= set(call)
        assert options(call, "--pull") == ["never"]
        assert options(call, "--user") == ["pwuser"]
        assert options(call, "--cap-drop") == ["ALL"]
        assert options(call, "--security-opt") == ["no-new-privileges"]
        assert options(call, "--memory") and options(call, "--pids-limit")
        given = {word.split("=")[0] for word in call}
        assert not given & {"-v", "--volume", "--mount", "-e", "--env", "--env-file"}
        assert not given & {"--ipc", "--privileged", "--cap-add", "--pid", "--device"}
    assert options(server, "--network") == [name]
    assert options(server, "--shm-size") == ["512m"]
    assert not options(server, "-p")
    assert options(relay, "--network") == ["rootproof_default", f"name={name},alias=shop-relay"]
    assert options(relay, "-p") == ["127.0.0.1::3005"]
    assert relay[-3:] == ["relay", "3000=frontend:3000", f"3005={name}-browser:3005"]


def test_every_run_has_a_secret_that_only_the_server_and_rootproof_know(docker):
    servers = []
    for _ in range(2):
        with DockerSandbox().start() as box:
            servers.append(box.server)
            assert box.server.split("/")[-1] not in repr(box)

    first, second = (server.split("/")[-1] for server in servers)
    assert re.fullmatch(r"[0-9a-f]{32}", first) and first != second
    # The server gets it on its input, so it is on no command line.
    assert [call[1:] for call in docker.made("given", "server")] == [
        ["server", f"{first}\n"],
        ["server", f"{second}\n"],
    ]
    for secret in (first, second):
        assert not [c for c in docker.calls() if c[0] != "given" and secret in " ".join(c)]


def test_a_server_that_cannot_be_reached_is_an_error_without_its_address():
    class Nowhere:
        @contextmanager
        def start(self):
            yield Box("ws://127.0.0.1:1/0123456789abcdef", "http://shop-relay:3000")

    with pytest.raises(BrowserFailure) as failure, PlaywrightBrowser(Nowhere()).session("desktop"):
        pass

    assert "0123456789abcdef" not in "".join(traceback.format_exception(failure.value))


def test_every_run_has_names_of_its_own(docker):
    with DockerSandbox().start(), DockerSandbox().start():
        pass

    assert len({call[-1] for call in docker.made("network", "create")}) == 2


def test_the_person_who_runs_rootproof_says_where_the_shop_is(docker, monkeypatch):
    monkeypatch.setenv("ROOTPROOF_SHOP_NETWORK", "other_default")
    monkeypatch.setenv("ROOTPROOF_SHOP_TARGET", "web:8080")
    with DockerSandbox().start():
        pass

    relay = docker.made("run")[1]
    assert options(relay, "--network")[0] == "other_default"
    assert "3000=web:8080" in relay


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("ROOTPROOF_SHOP_NETWORK", "--privileged"),
        ("ROOTPROOF_SHOP_NETWORK", "name=other,alias=x"),
        ("ROOTPROOF_SHOP_TARGET", "frontend"),
        ("ROOTPROOF_SHOP_TARGET", "frontend:3000 3001=flags:8002"),
    ],
)
def test_a_setting_that_is_not_what_it_should_be_starts_nothing(
    docker, monkeypatch, setting, value
):
    monkeypatch.setenv(setting, value)
    with pytest.raises(BrowserFailure, match=setting), DockerSandbox().start():
        pass

    assert docker.calls() == []


def ends(docker: Docker) -> None:
    """Both containers are gone, and then the network."""
    [network] = docker.made("network", "create")
    name = network[-1]
    removed = [call[-1] for call in docker.made("rm", "-f")]
    assert removed == [f"{name}-browser", f"{name}-relay"]
    assert docker.calls()[-1] == ["network", "rm", name]


def test_a_run_removes_what_it_started(docker):
    with DockerSandbox().start():
        pass

    assert {tuple(call) for call in docker.made("ended")} == {
        ("ended", "server"),
        ("ended", "relay"),
    }
    ends(docker)


def test_a_run_that_fails_removes_what_it_started(docker):
    with pytest.raises(ZeroDivisionError), DockerSandbox().start():
        1 / 0  # noqa: B018

    ends(docker)


@pytest.mark.parametrize("role", ["server", "relay"])
def test_a_container_that_dies_at_the_start_is_an_error_and_nothing_stays(docker, role):
    docker.save(dies=[role])
    with pytest.raises(BrowserFailure, match="can't start the browser"), DockerSandbox().start():
        pass

    ends(docker)


@pytest.mark.parametrize("version", ["27.5.1", "20.10.24"])
def test_an_older_docker_is_refused_and_nothing_is_started(docker, version):
    docker.save(version=version)
    with pytest.raises(BrowserFailure, match=r"Docker 28\.0 or newer"), DockerSandbox().start():
        pass

    assert [call[0] for call in docker.calls()] == ["version"]


def test_docker_that_is_not_running_is_an_error(docker):
    docker.save(refuse=["version"])
    with pytest.raises(BrowserFailure, match="Docker isn't available"), DockerSandbox().start():
        pass


def test_a_machine_without_docker_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(BrowserFailure, match="Docker isn't installed"), DockerSandbox().start():
        pass


@pytest.mark.parametrize(
    ("refused", "reason"),
    [
        (["network create", "image inspect"], "make browser-image"),
        (["network create", "network inspect"], "no Docker network rootproof_default"),
        (["network create"], "can't start the browser's containers"),
    ],
)
def test_the_reason_says_what_is_missing(docker, refused, reason):
    docker.save(refuse=refused)
    with pytest.raises(BrowserFailure, match=reason), DockerSandbox().start():
        pass

    assert docker.made("run") == []


def test_only_leftovers_older_than_a_run_can_live_are_removed(docker):
    old, young = "2027-01-02T11:49:00Z", "2027-01-02T11:51:00.5Z"
    docker.save(
        containers={"old-box": old, "young-box": young},
        networks={"old-net": old, "young-net": young},
    )
    with DockerSandbox().start():
        pass

    assert ["rm", "-f", "old-box"] in docker.calls()
    assert ["network", "rm", "old-net"] in docker.calls()
    assert not [call for call in docker.calls() if call[-1] in ("young-box", "young-net")
                and "rm" in call]  # fmt: skip
    # Only what Rootproof started is looked at.
    assert options(docker.made("ps")[0], "--filter") == ["label=rootproof.run"]
    assert options(docker.made("network", "ls")[0], "--filter") == ["label=rootproof.run"]


def test_containers_live_as_long_as_the_cleanup_thinks():
    root = Path(__file__).parents[3]
    script = (root / "infra/browser-supervise.js").read_text()

    assert "const LIFETIME_MS = 10 * 60 * 1000;" in script
    assert docker_sandbox.LIFETIME_S == 10 * 60
