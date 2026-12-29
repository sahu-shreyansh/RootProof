"""A flag check must not show up in anything an investigating agent can read.

Most tests run the real telemetry setup in a process of its own and look at what really leaves
it: the log records and spans sent to the collector, stdout and stderr.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple

import httpx
import pytest
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from shoplab.common import flags

TESTS = Path(__file__).parent


class Run(NamedTuple):
    stdout: str
    stderr: str
    logs: list[dict[str, str]]  # each record's body and attributes
    events: list[dict[str, str]]  # attributes of each span's exception events
    everything: str  # all of the above, and the spans as sent

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.stdout.splitlines() if line.startswith("{")]


@contextmanager
def serve(handler: type[BaseHTTPRequestHandler]):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


class Failing(BaseHTTPRequestHandler):
    """A flag service that answers every read with a 500."""

    def do_GET(self):
        self.send_response(500)
        self.end_headers()

    def log_message(self, *args):
        pass


@contextmanager
def refused():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    yield f"http://127.0.0.1:{port}"


FLAG_SERVICES = {"refused": refused, "500": lambda: serve(Failing)}


def run(script: str, **env: str) -> Run:
    """Run a script against a fake collector, and return everything it wrote or sent."""
    logs: list[dict[str, str]] = []
    events: list[dict[str, str]] = []
    sent: list[str] = []

    def strings(attributes) -> dict[str, str]:
        return {a.key: a.value.string_value for a in attributes}

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/v1/logs":
                request = ExportLogsServiceRequest.FromString(data)
                for resource in request.resource_logs:
                    for scope in resource.scope_logs:
                        logs.extend(
                            {"body": r.body.string_value} | strings(r.attributes)
                            for r in scope.log_records
                        )
            else:
                request = ExportTraceServiceRequest.FromString(data)
                for resource in request.resource_spans:
                    for scope in resource.scope_spans:
                        for span in scope.spans:
                            events.extend(
                                strings(e.attributes) for e in span.events if e.name == "exception"
                            )
            sent.append(str(request))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    # A real file: Python prints no source lines for code passed with -c.
    with serve(Collector) as endpoint, tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "script.py")
        path.write_text(script)
        done = subprocess.run(
            [sys.executable, str(path)],
            env=os.environ
            | {
                "OTEL_EXPORTER_OTLP_ENDPOINT": endpoint,
                "NO_PROXY": "127.0.0.1",
                "PYTHONPATH": str(TESTS),
            }
            | env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    everything = "\n".join([done.stdout, done.stderr, *sent])
    return Run(done.stdout, done.stderr, logs, events, everything)


API = """
from fastapi.testclient import TestClient
from shoplab.api.main import app

print("status", TestClient(app).get("/storefront").status_code)
"""

# The same worker class that the worker process runs.
WORKER = """
from rq.serializers import JSONSerializer
from shoplab.common import telemetry
from shoplab.common.queue import orders_queue
from shoplab.worker.main import ShopWorker as Worker

telemetry.setup("shoplab-worker")
queue = orders_queue()
queue.connection.flushdb()
with telemetry.tracer.start_as_current_span("enqueue"):
    job = queue.enqueue("flag_jobs.confirm_with_check", "o_1", carrier=telemetry.inject())
Worker([queue], connection=queue.connection, serializer=JSONSerializer).work(
    burst=True, logging_level="WARNING"
)
print("job", job.get_status(refresh=True).value, job.id in queue.failed_job_registry)
"""


@pytest.mark.parametrize("failure", FLAG_SERVICES)
@pytest.mark.parametrize("service", ["api", "worker"])
def test_a_failed_flag_read_names_no_flag(service, failure):
    with FLAG_SERVICES[failure]() as flags_url:
        result = run(API if service == "api" else WORKER, FLAGS_URL=flags_url)

    address = flags_url.removeprefix("http://")
    for secret in ("B000", address, "/flags/", "is_on"):
        assert secret not in result.everything, f"{secret!r} leaked"

    # The failure itself is still there to be found, by the same fields everywhere.
    assert ("status 500" if service == "api" else "job failed True") in result.stdout
    failed = [r for r in result.logs if r.get("exception.type") == "ConfigUnavailable"]
    assert [r["exception.message"] for r in failed] == ["configuration service unavailable"]
    assert ", in " in failed[0]["exception.stacktrace"]
    printed = [x for x in result.lines() if x.get("exception.type") == "ConfigUnavailable"]
    assert [x["exception.message"] for x in printed] == ["configuration service unavailable"]
    assert printed[0]["exception.stacktrace"] == failed[0]["exception.stacktrace"]
    assert "ConfigUnavailable" in str([e["exception.type"] for e in result.events])
    assert failed[0]["request_id" if service == "api" else "job_id"]


ORDINARY_ERROR = """
from fastapi.testclient import TestClient
from shoplab.api.main import app
from shoplab.common import db

def look_up():
    raise KeyError("missing-thing")  # SOURCE-MARKER

def broken():
    try:
        look_up()
    except KeyError as error:
        raise RuntimeError("could not load") from error  # SOURCE-MARKER

db.transaction = broken
TestClient(app).get("/products")
"""


def test_other_errors_keep_type_message_file_and_function_but_no_source():
    result = run(ORDINARY_ERROR)

    assert "SOURCE-MARKER" not in result.everything
    assert ", line " not in result.everything
    record = next(r for r in result.logs if r["body"] == "unhandled error")
    assert record["exception.type"] == "RuntimeError"
    assert record["exception.message"] == "could not load"
    line = next(x for x in result.lines() if x["message"] == "unhandled error")
    span = result.events[0]
    for stacktrace in (
        record["exception.stacktrace"],
        line["exception.stacktrace"],
        span["exception.stacktrace"],
    ):
        assert ", in look_up" in stacktrace
        assert ", in broken" in stacktrace
        assert "KeyError" in stacktrace
    assert line["exception.type"] == "RuntimeError"


CRASH = """
import threading
from shoplab.common import telemetry

telemetry.setup("shoplab-test")

def fail():
    raise RuntimeError("crashed")  # SOURCE-MARKER

thread = threading.Thread(target=fail)
thread.start()
thread.join()
fail()
"""


def test_uncaught_crashes_print_no_source():
    result = run(CRASH)

    assert "SOURCE-MARKER" not in result.everything
    crashed = [r for r in result.logs if r.get("exception.message") == "crashed"]
    assert len(crashed) == 2  # one from the thread, one from the main program


TRACEBACK_IN_MESSAGE = """
import logging, traceback
from shoplab.common import telemetry

telemetry.setup("shoplab-test")
try:
    raise RuntimeError("no start")  # SOURCE-MARKER
except RuntimeError:
    logging.getLogger("uvicorn.error").error("Startup failed\\n" + traceback.format_exc())
"""


def test_a_traceback_written_into_a_message_is_cleaned_too():
    """Some libraries format the traceback themselves, such as uvicorn when startup fails."""
    result = run(TRACEBACK_IN_MESSAGE)

    assert "SOURCE-MARKER" not in result.everything
    body = next(r["body"] for r in result.logs if r["body"].startswith("Startup failed"))
    assert "RuntimeError: no start" in body


UVICORN = """
import threading, time
import httpx, uvicorn
from fastapi.responses import StreamingResponse

config = uvicorn.Config("shoplab.api.main:app", host="127.0.0.1", port=0)
config.load()
from shoplab.api.main import app

def stream():
    yield b"start"
    raise RuntimeError("failed mid-response")  # SOURCE-MARKER

app.get("/broken-stream")(lambda: StreamingResponse(stream()))
server = uvicorn.Server(config)
thread = threading.Thread(target=server.run)
thread.start()
while not server.started:
    time.sleep(0.05)
port = server.servers[0].sockets[0].getsockname()[1]
try:
    httpx.get(f"http://127.0.0.1:{port}/broken-stream", trust_env=False)
except httpx.HTTPError:
    print("response cut off")
server.should_exit = True
thread.join()
"""


def test_a_real_server_failing_mid_response_prints_no_source():
    result = run(UVICORN)

    assert "response cut off" in result.stdout
    assert "SOURCE-MARKER" not in result.everything
    assert any(r["body"].startswith("Exception in ASGI application") for r in result.logs)


class Broken:
    def __init__(self, answer):
        self.answer = answer

    def get(self, url):
        if isinstance(self.answer, Exception):
            raise self.answer
        return httpx.Response(200, text=self.answer, request=httpx.Request("GET", "http://x"))


@pytest.mark.parametrize(
    "answer",
    [httpx.ReadTimeout("timed out"), "not json", "{}", '{"enabled": null}'],
    ids=["timeout", "not-json", "no-field", "not-a-bool"],
)
def test_any_failed_read_raises_one_neutral_error(monkeypatch, answer):
    monkeypatch.setattr(flags, "_client", lambda: Broken(answer))

    with pytest.raises(Exception) as caught:
        flags.is_on("B000")

    assert type(caught.value).__name__ == "ConfigUnavailable"
    assert str(caught.value) == "configuration service unavailable"
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
