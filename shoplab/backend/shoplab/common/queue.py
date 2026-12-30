"""The orders queue. Each job carries the trace context of the request that created it."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import cache

from opentelemetry import trace
from redis import Redis, RedisError
from rq import Queue
from rq.serializers import JSONSerializer

from shoplab.common import settings, telemetry


@cache
def orders_queue() -> Queue:
    return Queue("orders", connection=Redis.from_url(settings.REDIS_URL), serializer=JSONSerializer)


# A dead worker is known to be dead once this has run out.
HEARTBEAT_TTL_S = 5


def _alive_key(worker: str) -> str:
    return f"shoplab:worker:alive:{worker}"


def worker_is_alive(connection: Redis, worker: str) -> bool:
    return bool(connection.exists(_alive_key(worker)))


@contextmanager
def heartbeat(connection: Redis, worker: str) -> Iterator[None]:
    """Keep saying that ``worker`` is alive. RQ's own heartbeat stops while a job runs here."""
    done = threading.Event()

    def beat() -> None:
        with suppress(RedisError):  # the worker reports a lost Redis itself
            connection.set(_alive_key(worker), 1, ex=HEARTBEAT_TTL_S)

    def keep_beating() -> None:
        while not done.wait(1):
            beat()

    beat()
    thread = threading.Thread(target=keep_beating, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        connection.delete(_alive_key(worker))


def enqueue_confirmation(order_id: str) -> None:
    with telemetry.tracer.start_as_current_span(
        "orders enqueue", kind=trace.SpanKind.PRODUCER, attributes={"order.id": order_id}
    ):
        orders_queue().enqueue(
            "shoplab.worker.jobs.confirm_order", order_id, carrier=telemetry.inject()
        )
