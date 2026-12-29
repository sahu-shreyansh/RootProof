"""Reads bug flags from the flag service.

Flags are read on every use, with no cache, so a switch takes effect on the next request.
If the service can't be reached, the error is raised: treating a flag as off when it is
on would silently spoil a benchmark run.

Flag reads never appear in traces or logs. An investigator reads that telemetry, and a
line saying "B001 is on" would hand it the answer.
"""

from functools import cache

import httpx
from opentelemetry.instrumentation.utils import suppress_instrumentation

from shoplab.common import settings


@cache
def _client() -> httpx.Client:
    return httpx.Client(base_url=settings.FLAGS_URL, timeout=2)


def is_on(flag_id: str) -> bool:
    with suppress_instrumentation():
        response = _client().get(f"/flags/{flag_id}")
    response.raise_for_status()
    return response.json()["enabled"]
