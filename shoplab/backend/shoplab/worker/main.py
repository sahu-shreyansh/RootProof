"""Orders worker process.

SimpleWorker runs jobs in this process instead of forking one per job. The telemetry
exporters then keep running between jobs.
"""

from rq import SimpleWorker
from rq.serializers import JSONSerializer

from shoplab.common import telemetry
from shoplab.common.queue import orders_queue


def main() -> None:
    telemetry.setup("shoplab-worker")
    queue = orders_queue()
    SimpleWorker([queue], connection=queue.connection, serializer=JSONSerializer).work(
        logging_level="WARNING"
    )


if __name__ == "__main__":
    main()
