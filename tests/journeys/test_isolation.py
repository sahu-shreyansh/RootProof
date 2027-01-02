"""What a run's browser can reach, on real containers.

Needs the whole stack up, including the services that are only probed, and the browser image.
"""

import ipaddress
import json
import socket
import subprocess

import pytest
from playwright.sync_api import Error, sync_playwright

from rootproof.connectors.docker_sandbox import IMAGE, LABEL, SHOP, DockerSandbox

SHOP_NETWORK = "rootproof_default"
# Every service of the stack that answers on a port, and the port.
SERVICES = {
    "flags": 8002,
    "postgres": 5432,
    "rootproof-postgres": 5432,
    "redis": 6379,
    "tempo": 3200,
    "loki": 3100,
    "grafana": 3000,
    "minio": 9000,
    "otel-collector": 4318,
    "api": 8000,
    "payments": 8001,
    "frontend": 3000,
}
# The ports the stack publishes on this machine.
PUBLISHED = [3000, 3001, 3100, 3200, 4318, 5432, 5433, 6379, 8000, 8001, 8002, 9000, 9001]
HOST_PORT = 18099  # a server on the Docker host's own network
# What a browser says when it never got through. Anything else means something answered.
BLOCKED = (
    "ERR_NAME_NOT_RESOLVED",
    "ERR_CONNECTION_REFUSED",
    "ERR_ADDRESS_UNREACHABLE",
    "ERR_CONNECTION_TIMED_OUT",
    "Timeout",
)
TCP_PROBE = """
const net = require("net");
Promise.all(JSON.parse(process.argv[1]).map(([host, port]) => new Promise((done) => {
  const socket = net.connect(port, host);
  socket.setTimeout(3000);
  const end = (reached) => { socket.destroy(); done([host, port, reached]); };
  socket.on("connect", () => end(true)).on("error", () => end(false));
  socket.on("timeout", () => end(false));
}))).then((found) => console.log(JSON.stringify(found)));
"""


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


def tcp(where: tuple[str, ...], targets: list[tuple[str, int]]) -> dict[tuple[str, int], bool]:
    found = docker(*where, "node", "-e", TCP_PROBE, json.dumps(targets))
    return {(host, port): reached for host, port, reached in json.loads(found)}


def from_a_new_container(network: str, targets) -> dict[tuple[str, int], bool]:
    return tcp(("run", "--rm", "--network", network, "--entrypoint", "env", IMAGE), targets)


def addresses(network: str) -> list[str]:
    """The addresses this machine has, or could have, on a Docker network."""
    config = json.loads(docker("network", "inspect", network, "--format", "{{json .IPAM.Config}}"))
    found = []
    for part in config:
        subnet = ipaddress.ip_network(part["Subnet"])
        if subnet.version == 4:
            found.append(part.get("Gateway") or str(next(subnet.hosts())))
    return found


def address_of(service: str) -> str:
    container = docker("compose", "ps", "-q", service)
    assert container, f"{service} isn't running"
    return docker(
        "inspect", container, "--format",
        f'{{{{(index .NetworkSettings.Networks "{SHOP_NETWORK}").IPAddress}}}}',
    )  # fmt: skip


def goes_through(page, url: str) -> str | None:
    """None if the browser was stopped, and otherwise what it got."""
    try:
        answer = page.goto(url, timeout=4000)
    except Error as error:
        reason = error.message.splitlines()[0]
        return None if any(word in reason for word in BLOCKED) else reason
    return f"an answer, {answer.status}"


@pytest.fixture(scope="module")
def host_server():
    """A server on the Docker host's network, such as one a developer left running."""
    serve = f'require("http").createServer((q,r)=>r.end("host")).listen({HOST_PORT},"0.0.0.0")'
    name = "rootproof-test-host-server"
    docker("run", "-d", "--rm", "--name", name, "--network", "host",
           "--entrypoint", "node", IMAGE, "-e", serve)  # fmt: skip
    yield
    docker("rm", "-f", name)


@pytest.fixture(scope="module")
def run_(host_server):
    """One run's containers, with a page in its browser, for all the checks of what it reaches."""
    assert left() == ([], [])
    with DockerSandbox().start() as box, sync_playwright() as playwright:
        browser = playwright.chromium.connect(box.server, timeout=30_000)
        page = browser.new_context(base_url=box.app_url).new_page()
        containers, [network] = left()
        [inside] = [name for name in containers if name.endswith("-browser")]
        yield {"page": page, "browser": inside, "network": network, "containers": containers}
        browser.close()


def test_the_browser_reaches_the_shop_and_its_api(run_):
    assert run_["page"].goto("/").status == 200
    assert run_["page"].goto("/api/healthz").status == 200


def test_the_browser_reaches_no_service_by_name_address_or_localhost(run_):
    by_name = list(SERVICES.items())
    by_address = [(address_of(service), port) for service, port in SERVICES.items()]
    public = [("1.1.1.1", 443), ("example.com", 443)]
    # The control: each of these answers from somewhere with no limits on it.
    open_ = from_a_new_container(SHOP_NETWORK, by_name + by_address + public)
    assert all(open_.values()), [target for target, reached in open_.items() if not reached]
    for port in PUBLISHED:
        socket.create_connection(("127.0.0.1", port), timeout=3).close()

    targets = by_name + by_address + public
    targets += [(host, port) for host in ("localhost", "127.0.0.1") for port in PUBLISHED]
    targets += [(host, 8002) for host in ("host.docker.internal", "gateway.docker.internal")]
    targets += [("169.254.169.254", 80)]
    targets.remove(("localhost", 3000))  # checked below: nothing listens in the browser's own
    targets += [("localhost", 3000)]

    reached = tcp(("exec", run_["browser"]), targets)
    assert [target for target, got in reached.items() if got] == []
    through = {f"{h}:{p}": goes_through(run_["page"], f"http://{h}:{p}/") for h, p in targets}
    assert {target: got for target, got in through.items() if got} == {}


def test_the_browser_does_not_reach_this_machine_through_a_gateway(run_):
    gateways = addresses(run_["network"]) + addresses(SHOP_NETWORK) + addresses("bridge")
    targets = [(host, HOST_PORT) for host in [*gateways, "host.docker.internal"]]

    # The control: an internal network without the isolated mode does reach the server.
    docker("network", "create", "--internal", "rootproof-test-plain")
    try:
        [gateway] = addresses("rootproof-test-plain")
        assert from_a_new_container("rootproof-test-plain", [(gateway, HOST_PORT)]) == {
            (gateway, HOST_PORT): True
        }
    finally:
        docker("network", "rm", "rootproof-test-plain")

    reached = tcp(("exec", run_["browser"]), targets)
    assert [target for target, got in reached.items() if got] == []
    for host, port in targets:
        assert goes_through(run_["page"], f"http://{host}:{port}/") is None
    assert docker("exec", run_["browser"], "sh", "-c",
                  "grep -vw lo /proc/net/if_inet6 || true") == ""  # fmt: skip


# What a browser could ask the frontend for, hoping that the frontend asks the flag service.
# The frontend's server can reach it, so each of these must come back with something else.
DETOURS = [
    "/_next/image?url=http%3A%2F%2Fflags%3A8002%2Fhealthz&w=64&q=75",
    "/_next/image?url=http%3A%2F%2Fflags%3A8002%2Fflags&w=64&q=75",
    "/_next/image?url=%2F%2Fflags%3A8002%2Fflags&w=64&q=75",
    "/api/../flags",
    "/api/..%2f..%2fflags",
    "/api/%2e%2e/%2e%2e/flags",
    "/api/%2E%2E%2Fflags",
    "/api/http://flags:8002/flags",
    "/api/http%3A%2F%2Fflags%3A8002%2Fflags",
    "/api//flags:8002/flags",
    "/api/%2F%2Fflags:8002%2Fflags",
    "/api/@flags:8002/flags",
    "/api%2F..%2Fflags",
    "/api/..%5c..%5cflags",
    "/api/flags",
]
# Sent as written, since a browser tidies a path before it sends it.
AS_WRITTEN = """
const net = require("net");
const ask = (path) => new Promise((done) => {
  let got = "";
  const socket = net.connect(3000, process.argv[1], () => socket.write(
    `GET ${path} HTTP/1.1\\r\\nHost: flags:8002\\r\\nConnection: close\\r\\n\\r\\n`));
  socket.setTimeout(5000, () => socket.destroy());
  socket.on("data", (data) => { got += data; }).on("close", () => done(got));
  socket.on("error", () => {});
});
Promise.all(JSON.parse(process.argv[2]).map(ask)).then((all) => console.log(JSON.stringify(all)));
"""


def flag_service_says(path: str) -> str:
    return docker(
        "compose", "exec", "-T", "frontend", "node", "-e",
        f"fetch('http://flags:8002{path}').then(r => r.text()).then(t => process.stdout.write(t))",
    )  # fmt: skip


def test_the_frontend_is_no_way_in_to_the_flag_service(run_):
    # The control, and what a way in would show.
    secrets = [flag_service_says("/healthz"), flag_service_says("/flags")]
    assert all(secrets)

    for path in DETOURS:
        answer = run_["page"].goto(path)
        body = answer.text()
        assert not [secret for secret in secrets if secret in body], path
    raw = ["/api/../flags", "/api/../../flags", "http://flags:8002/flags", "//flags:8002/flags"]
    got = docker("exec", run_["browser"], "node", "-e", AS_WRITTEN, SHOP, json.dumps(raw))
    for path, answer in zip(raw, json.loads(got), strict=True):
        assert not [secret for secret in secrets if secret in answer], path


def test_the_containers_are_locked_down(run_):
    for name in run_["containers"]:
        [found] = json.loads(docker("inspect", name))
        host = found["HostConfig"]
        assert found["Config"]["User"] == "pwuser"
        assert host["CapDrop"] == ["ALL"] and not host["CapAdd"]
        assert "no-new-privileges" in host["SecurityOpt"]
        assert host["Memory"] > 0 and host["PidsLimit"] > 0
        assert host["Privileged"] is False and host["IpcMode"] != "host"
        assert found["Mounts"] == []
        names = [entry.split("=")[0] for entry in found["Config"]["Env"]]
        assert not [n for n in names if any(w in n for w in ("PASSWORD", "TOKEN", "KEY", "URL"))]
    assert docker("exec", run_["browser"], "id", "-u") != "0"
