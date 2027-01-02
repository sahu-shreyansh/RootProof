"""One set of containers per browser run, which can reach the shop's pages and nothing else.

A run has an internal Docker network of its own, in the isolated gateway mode, so that this
machine is not on it either. Two containers sit there: the Playwright server, and a relay that
is also on the shop's network. The relay forwards two things, both fixed when it starts: the
browser's requests to the shop's pages, and this machine's calls to the Playwright server.

The other containers on the shop's network can reach the relay too. So the server answers only at
a path that is a secret, new for every run, which is never logged or put in an error.

Which network and address the shop has is set by whoever runs Rootproof, never by an agent.
"""

import json
import os
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime

from rootproof.connectors.browser import BrowserFailure

IMAGE = "rootproof-browser:1.66.1"
MIN_DOCKER = 28  # the first version with the isolated gateway mode
LIFETIME_S = 600  # the same as in infra/browser-supervise.js
LABEL = "rootproof.run"
SHOP = "shop-relay"  # what the shop is called inside a run
START_S = 60


@dataclass(frozen=True)
class Box:
    # Where the Playwright server is, from this machine. It ends in the run's secret.
    server: str = field(repr=False)
    app_url: str  # where the shop is, from the browser


class _Refused(Exception):
    """Docker answered with an error."""


class DockerSandbox:
    def __init__(
        self,
        network: str | None = None,
        target: str | None = None,
        image: str = IMAGE,
    ) -> None:
        self.network = network or os.environ.get("ROOTPROOF_SHOP_NETWORK") or "rootproof_default"
        self.target = target or os.environ.get("ROOTPROOF_SHOP_TARGET") or "frontend:3000"
        self.image = image

    @contextmanager
    def start(self) -> Iterator[Box]:
        self._check()
        self._sweep()
        run = secrets.token_hex(6)
        network, browser, relay = f"rp-{run}", f"rp-{run}-browser", f"rp-{run}-relay"
        label = f"{LABEL}={run}"
        secret = secrets.token_hex(16)
        started: list[subprocess.Popen] = []
        try:
            try:
                _docker(
                    "network", "create", "--internal", "--ipv6=false",
                    "-o", "com.docker.network.bridge.gateway_mode_ipv4=isolated",
                    "--label", label, network,
                )  # fmt: skip
                self._container(
                    started, browser, label, "Listening on",
                    ["--network", network, "--shm-size", "512m",
                     "--memory", "1g", "--pids-limit", "512"],
                    ["server"],
                    given=secret,
                )  # fmt: skip
                self._container(
                    started, relay, label, "ready",
                    ["--network", self.network, "--network", f"name={network},alias={SHOP}",
                     "-p", "127.0.0.1::3005", "--memory", "128m", "--pids-limit", "64"],
                    ["relay", f"3000={self.target}", f"3005={browser}:3005"],
                )  # fmt: skip
                address = _docker("port", relay, "3005/tcp").splitlines()[0]
            except _Refused:
                raise BrowserFailure(self._why()) from None
            yield Box(f"ws://{address}/{secret}", f"http://{SHOP}:3000")
        finally:
            _remove(started, [browser, relay], network)

    def _check(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", self.network):
            raise BrowserFailure("ROOTPROOF_SHOP_NETWORK is not a network's name")
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]*:\d{1,5}", self.target):
            raise BrowserFailure("ROOTPROOF_SHOP_TARGET is not a name and a port")
        try:
            version = _docker("version", "--format", "{{.Server.Version}}")
        except _Refused:
            raise BrowserFailure("Docker isn't available") from None
        if int(version.split(".")[0]) < MIN_DOCKER:
            raise BrowserFailure(
                f"an isolated browser needs Docker {MIN_DOCKER}.0 or newer, and this is {version}"
            )

    def _why(self) -> str:
        """Why the containers didn't start, as far as can be told."""
        for asked, missing in (
            (("image", "inspect", self.image), "its image isn't built: run `make browser-image`"),
            (("network", "inspect", self.network), f"there is no Docker network {self.network}"),
        ):
            try:
                _docker(*asked)
            except _Refused:
                return f"can't start the browser: {missing}"
        return "can't start the browser's containers"

    def _sweep(self) -> None:
        """Remove what runs left behind. Nothing younger than a run can live is touched."""
        with suppress(_Refused, ValueError):
            now = _when(_docker("info", "--format", "{{json .SystemTime}}"))
            for kind, listing, removal in (
                ("container", ("ps", "-aq"), ("rm", "-f")),
                ("network", ("network", "ls", "-q"), ("network", "rm")),
            ):
                for found in _docker(*listing, "--filter", f"label={LABEL}").split():
                    # Another run may remove it first.
                    with suppress(_Refused, ValueError):
                        made = _docker(kind, "inspect", "--format", "{{json .Created}}", found)
                        if (now - _when(made)).total_seconds() > LIFETIME_S:
                            _docker(*removal, found)

    def _container(
        self,
        started: list,
        name: str,
        label: str,
        ready: str,
        options: list[str],
        command: list[str],
        given: str | None = None,
    ) -> None:
        """Start a container that lives only as long as this process holds its input open."""
        process = subprocess.Popen(  # noqa: S603
            ["docker", "run", "-i", "--rm", "--init", "--pull", "never",  # noqa: S607
             "--name", name, "--label", label, "--user", "pwuser", "--cap-drop", "ALL",
             "--security-opt", "no-new-privileges", *options, self.image, *command],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )  # fmt: skip
        started.append(process)
        if given:
            with suppress(OSError):  # it may have ended already, which is seen below
                process.stdin.write(f"{given}\n".encode())
                process.stdin.flush()
        seen = threading.Event()

        def read() -> None:
            # To the end, so that the container is never stopped by a full pipe.
            for line in process.stdout:
                if ready.encode() in line:
                    seen.set()

        threading.Thread(target=read, daemon=True).start()
        deadline = time.monotonic() + START_S
        while not seen.wait(0.05):
            if process.poll() is not None or time.monotonic() > deadline:
                raise _Refused


def _remove(started: list, containers: list[str], network: str) -> None:
    for process in started:
        with suppress(OSError):
            process.stdin.close()
    for process in started:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    for name in containers:
        with suppress(_Refused, BrowserFailure):
            _docker("rm", "-f", name)
    for _ in range(25):  # a container that is being removed holds on to its network
        try:
            _docker("network", "rm", network)
            return
        except BrowserFailure:
            return
        except _Refused as refused:
            if "not found" in str(refused):
                return
            time.sleep(0.2)


def _docker(*args: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603
            ["docker", *args],  # noqa: S607
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=START_S,
        )
    except FileNotFoundError:
        raise BrowserFailure("Docker isn't installed here") from None
    except subprocess.TimeoutExpired:
        raise BrowserFailure("Docker didn't answer") from None
    if done.returncode:
        raise _Refused(done.stderr.strip())
    return done.stdout.strip()


def _when(text: str) -> datetime:
    return datetime.fromisoformat(json.loads(text))
