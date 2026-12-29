"""Orders worker process.

SimpleWorker runs jobs in this process instead of forking one per job. The telemetry
exporters then keep running between jobs.
"""

import logging

from rq import SimpleWorker
from rq.job_lifecycle import call_exception_handlers
from rq.serializers import JSONSerializer

from shoplab.common import telemetry
from shoplab.common.queue import heartbeat, orders_queue

log = logging.getLogger("shoplab.worker")


class ShopWorker(SimpleWorker):
    """A failed job is logged with its exception, so that telemetry can clean it.

    RQ's own report writes the traceback, source lines and all, into the message, and logs
    the job's arguments beside it.
    """

    def work(self, *args, **kwargs):
        with heartbeat(self.connection, self.name):
            return super().work(*args, **kwargs)

    def handle_exception(self, job, *exc_info):
        try:
            carrier = job.kwargs.get("carrier", {})
        except Exception:
            carrier = {}  # the job itself can't be read
        with telemetry.trace_context(carrier):
            log.error("job %s failed", job.id, exc_info=exc_info, extra={"job_id": job.id})
        call_exception_handlers(self._exc_handlers, job, *exc_info)


def main() -> None:
    telemetry.setup("shoplab-worker")
    queue = orders_queue()
    ShopWorker([queue], connection=queue.connection, serializer=JSONSerializer).work(
        logging_level="WARNING"
    )


if __name__ == "__main__":
    main()
