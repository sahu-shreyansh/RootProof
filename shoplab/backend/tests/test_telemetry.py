"""The request ID and release version must reach every span and log line."""

import logging

import pytest
from conftest import run_worker
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from shoplab.api.main import app
from shoplab.common import telemetry

exporter = InMemorySpanExporter()


@pytest.fixture(scope="module", autouse=True)
def export_spans():
    trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(exporter))


@pytest.fixture
def records():
    """Log records as the exporters see them: after the filter that adds the IDs."""
    seen: list[logging.LogRecord] = []
    handler = logging.Handler()
    handler.addFilter(telemetry.RequestIdLogFilter())
    handler.emit = seen.append
    logging.getLogger().addHandler(handler)
    yield seen
    logging.getLogger().removeHandler(handler)


def test_checkout_is_one_trace_with_the_request_id_everywhere(asha, records):
    asha.put("/cart/items/p_mug", json={"quantity": 1})
    exporter.clear()
    records.clear()
    body = {"shipping_name": "Asha Rao", "shipping_address": "12 Lake Road, Pune"}
    response = asha.post("/orders", json=body)
    run_worker()

    request_id = response.headers["x-request-id"]
    spans = [s for s in exporter.get_finished_spans() if s.attributes.get("request.id")]
    names = {s.name for s in spans}
    assert {"POST /orders", "orders enqueue", "orders confirm", "POST /charges"} <= names
    assert {s.attributes["request.id"] for s in spans} == {request_id}
    assert len({s.context.trace_id for s in spans}) == 1
    assert {s.resource.attributes["service.version"] for s in spans} == {"test-release"}

    server = next(s for s in spans if s.name == "POST /orders")
    assert server.attributes["user.id"] == "u_asha"
    assert server.attributes["order.id"] == response.json()["id"]

    shop_logs = [r for r in records if r.name.startswith("shoplab.")]
    messages = {r.getMessage() for r in shop_logs}
    assert {"order placed", "charge succeeded", "order confirmed"} <= messages
    assert {r.request_id for r in shop_logs} == {request_id}
    assert {r.release for r in shop_logs} == {"test-release"}


def test_client_cannot_choose_the_request_id(api):
    response = api.get("/products", headers={"X-Request-ID": "mine", "baggage": "request.id=mine"})
    assert response.headers["x-request-id"].startswith("req_")
    assert response.headers["x-release-version"] == "test-release"


def test_unhandled_error_returns_the_request_id_and_is_logged(monkeypatch, records):
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr("shoplab.common.db.transaction", broken)
    response = TestClient(app).get("/products")
    assert response.status_code == 500
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert any(r.getMessage() == "unhandled error" and r.exc_info for r in records)


def test_duplicate_sign_up_keeps_the_email_out_of_spans(api):
    body = {"email": "asha@shoplab.test", "name": "A", "password": "long-enough"}
    exporter.clear()
    assert api.post("/users", json=body).status_code == 409
    assert "asha@shoplab.test" not in "".join(s.to_json() for s in exporter.get_finished_spans())


def test_flag_reads_leave_no_trace(api, records):
    exporter.clear()
    records.clear()
    api.get("/storefront")
    telemetry_text = "".join(s.to_json() for s in exporter.get_finished_spans())
    telemetry_text += "".join(r.getMessage() for r in records if r.name.startswith("shoplab."))
    assert "GET /storefront" in telemetry_text
    assert "B000" not in telemetry_text
