"""The orders queue. Each job carries the trace context of the request that created it."""

from functools import cache

from opentelemetry import trace
from redis import Redis
from rq import Queue
from rq.serializers import JSONSerializer

from shoplab.common import settings, telemetry


@cache
def orders_queue() -> Queue:
    return Queue("orders", connection=Redis.from_url(settings.REDIS_URL), serializer=JSONSerializer)


def enqueue_confirmation(order_id: str) -> None:
    with telemetry.tracer.start_as_current_span(
        "orders enqueue", kind=trace.SpanKind.PRODUCER, attributes={"order.id": order_id}
    ):
        orders_queue().enqueue(
            "shoplab.worker.jobs.confirm_order", order_id, carrier=telemetry.inject()
        )
