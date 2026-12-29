"""Settings, read from the environment. Defaults suit a process run outside Docker."""

import os


def _get(name: str, default: str) -> str:
    return os.environ.get(name) or default


RELEASE_VERSION = _get("RELEASE_VERSION", "dev")
ENVIRONMENT = _get("ENVIRONMENT", "local")

DATABASE_URL = _get("DATABASE_URL", "postgresql://shoplab:shoplab-local@localhost:5432/shoplab")
REDIS_URL = _get("REDIS_URL", "redis://localhost:6379/0")
PAYMENTS_URL = _get("PAYMENTS_URL", "http://localhost:8001")
FLAGS_URL = _get("FLAGS_URL", "http://localhost:8002")

# How long checkout waits for the payment provider before giving up.
PAYMENT_TIMEOUT_S = float(_get("PAYMENT_TIMEOUT_S", "5"))

# Telemetry is exported only when an endpoint is set, so tests need no collector.
OTLP_ENDPOINT = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
