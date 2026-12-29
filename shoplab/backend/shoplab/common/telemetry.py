"""Traces and logs for every ShopLab service.

Two values must be on every span and every log line:

* the release version, as the ``service.version`` resource attribute;
* the request ID, as ``request.id``. The API creates it and puts it in OpenTelemetry
  baggage, which travels with the trace context over HTTP and through the job queue.
"""

import json
import logging
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from opentelemetry import baggage, context, propagate, trace
from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from shoplab.common import settings

REQUEST_ID = "request.id"

log = logging.getLogger("shoplab.http")
tracer = trace.get_tracer("shoplab")


def new_request_id() -> str:
    return f"req_{uuid.uuid4().hex}"


def current_request_id() -> str | None:
    value = baggage.get_baggage(REQUEST_ID)
    return str(value) if value else None


def annotate(**fields: str) -> None:
    """Add business IDs, such as ``order_id``, to the current span as ``order.id``."""
    span = trace.get_current_span()
    for key, value in fields.items():
        span.set_attribute(key.replace("_", "."), value)


class RequestIdSpanProcessor(SpanProcessor):
    """Copies the request ID from baggage onto each span as it starts."""

    def on_start(self, span: Span, parent_context: context.Context | None = None) -> None:
        value = baggage.get_baggage(REQUEST_ID, parent_context)
        if value:
            span.set_attribute(REQUEST_ID, str(value))


class RequestIdLogFilter(logging.Filter):
    """Adds the request ID and release version to each log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        request_id = current_request_id()
        if request_id:
            record.request_id = request_id
        record.release = settings.RELEASE_VERSION
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line on stdout, for ``docker compose logs``."""

    FIELDS = (
        "request_id",
        "release",
        "user_id",
        "order_id",
        "http_method",
        "http_path",
        "http_status",
        "duration_ms",
    )

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span().get_span_context()
        line = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if span.is_valid:
            line["trace_id"] = trace.format_trace_id(span.trace_id)
        line |= {f: getattr(record, f) for f in self.FIELDS if hasattr(record, f)}
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line)


class MessageFormatter(logging.Formatter):
    """Only the message: the body of an exported log line.

    Level and logger name are exported as fields of their own, and so is a traceback.
    """

    def format(self, record: logging.LogRecord) -> str:
        return record.getMessage()


def setup(service: str) -> None:
    """Configure logging and tracing. Call once, when the process starts."""
    resource = Resource.create(
        {
            "service.name": service,
            "service.namespace": "shoplab",
            "service.version": settings.RELEASE_VERSION,
            "deployment.environment.name": settings.ENVIRONMENT,
        }
    )
    stdout = logging.StreamHandler(sys.stdout)
    stdout.setFormatter(JsonFormatter())
    handlers: list[logging.Handler] = [stdout]

    traces = TracerProvider(resource=resource)
    traces.add_span_processor(RequestIdSpanProcessor())
    if settings.OTLP_ENDPOINT:
        traces.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(), schedule_delay_millis=1000)
        )
        logs = LoggerProvider(resource=resource)
        logs.add_log_record_processor(
            BatchLogRecordProcessor(OTLPLogExporter(), schedule_delay_millis=1000)
        )
        exported = LoggingHandler(logger_provider=logs)
        # Without a formatter of its own, basicConfig gives it "LEVEL:logger:message".
        exported.setFormatter(MessageFormatter())
        handlers.append(exported)
    trace.set_tracer_provider(traces)

    for handler in handlers:
        handler.addFilter(RequestIdLogFilter())
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    # Our own middleware logs each request, with the request ID.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)

    PsycopgInstrumentor().instrument()
    HTTPXClientInstrumentor().instrument()


class RequestMiddleware:
    """Logs each request and turns unhandled errors into a JSON 500.

    ``edge=True`` is for the public API: it always creates the request ID itself, so a
    client can never choose one, and returns it with the release version on each response.
    """

    def __init__(self, app, edge: bool = False) -> None:
        self.app = app
        self.edge = edge

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] == "/healthz":
            return await self.app(scope, receive, send)

        token = None
        if self.edge:
            token = context.attach(baggage.set_baggage(REQUEST_ID, new_request_id()))
        request_id = current_request_id() or ""
        span = trace.get_current_span()
        span.set_attribute(REQUEST_ID, request_id)
        started = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_headers(message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                if self.edge:
                    message.setdefault("headers", []).extend(
                        [
                            (b"x-request-id", request_id.encode()),
                            (b"x-release-version", settings.RELEASE_VERSION.encode()),
                        ]
                    )
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_headers)
            except Exception as error:
                span.record_exception(error)
                log.exception("unhandled error")
                if response_started:
                    raise
                body = {"detail": "Something went wrong.", "request_id": request_id}
                await JSONResponse(body, 500)(scope, receive, send_with_headers)
            log.info(
                "%s %s -> %s",
                scope["method"],
                scope["path"],
                status,
                extra={
                    "http_method": scope["method"],
                    "http_path": scope["path"],
                    "http_status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
        finally:
            if token is not None:
                context.detach(token)


def instrument_app(app: FastAPI, *, edge: bool = False) -> None:
    app.add_middleware(RequestMiddleware, edge=edge)
    FastAPIInstrumentor.instrument_app(
        app, excluded_urls="healthz", exclude_spans=["receive", "send"]
    )


def inject() -> dict[str, str]:
    """The current trace context and baggage, as a dict that can travel with a job."""
    carrier: dict[str, str] = {}
    propagate.inject(carrier)
    return carrier


@contextmanager
def continue_trace(name: str, carrier: dict[str, str]) -> Iterator[None]:
    """Run a block as a span in the trace that ``carrier`` came from."""
    token = context.attach(propagate.extract(carrier))
    try:
        with tracer.start_as_current_span(name, kind=trace.SpanKind.CONSUMER):
            yield
    finally:
        context.detach(token)
