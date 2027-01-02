"""Keeps one of the shop's services running, except while a run's scenario has it stopped.

    python -m shoplab.flags.keeper worker shoplab.worker.main

The stop is a key in Redis that lives only as long as the run lock: see control.py. So the service
comes back when the run ends, and also when whoever held the lock has died.

Like the rest of this folder it sends no telemetry and logs nothing about a stop: nothing an
investigator reads may show that a service was stopped on purpose.
"""

import signal
import subprocess
import sys
import time
from contextlib import suppress
from functools import cache

from redis import Redis, RedisError

from shoplab.common import settings

POLL_S = 0.25
STATE_TTL_S = 5
# What RQ keeps of jobs. Its records of the workers themselves are left alone.
QUEUE_KEYS = ("job", "results", "executions", "queue", "wip", "finished", "failed", "deferred",
              "scheduled", "canceled")  # fmt: skip
# Only while the stop is there: a job that comes once it has gone is for the service to do.
_DROP = """if redis.call('exists', KEYS[1]) == 0 then return 0 end
for index = 2, #KEYS do redis.call('del', KEYS[index]) end
return 1"""


@cache
def store() -> Redis:
    return Redis.from_url(settings.REDIS_URL, decode_responses=True)


def stop_key(service: str) -> str:
    return f"shoplab:control:stop:{service}"


def state_key(service: str) -> str:
    return f"shoplab:control:state:{service}"


def queue_keys() -> list[str]:
    return sorted(key for kind in QUEUE_KEYS for key in store().scan_iter(f"rq:{kind}:*"))


def drop_jobs(service: str) -> None:
    """Forget the work that came while ``service`` was stopped. Done late, it would leave
    telemetry of a service that came back just after the run."""
    if left := queue_keys():
        store().eval(_DROP, len(left) + 1, stop_key(service), *left)


def _alive_keys() -> list[str]:
    return list(store().scan_iter("shoplab:worker:alive:*"))


class Keeper:
    def __init__(self, service: str, module: str) -> None:
        self.service = service
        self.command = [sys.executable, "-m", module]
        self.child: subprocess.Popen | None = None

    def _say(self, state: str) -> None:
        store().set(state_key(self.service), state, ex=STATE_TTL_S)

    def end(self) -> None:
        """End the service as an orderly shutdown would."""
        if self.child:
            self.child.terminate()
            try:
                self.child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
            self.child = None

    def step(self) -> None:
        if store().exists(stop_key(self.service)):
            self.end()
            drop_jobs(self.service)  # also here: a run whose server died releases nothing
            self._say("stopped")
            return
        if self.child is None:
            if stale := _alive_keys():
                store().delete(*stale)
            self.child = subprocess.Popen(self.command)  # noqa: S603
        self._say("running" if _alive_keys() else "starting")

    def run(self) -> int:
        """Until the service ends by itself: its container's restart policy takes it from there."""
        while True:
            with suppress(RedisError):  # the service reports a lost Redis itself
                self.step()
            if self.child and (code := self.child.poll()) is not None:
                return code or 1
            time.sleep(POLL_S)


def main() -> int:
    keeper = Keeper(*sys.argv[1:3])

    def leave(*_) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, leave)
    signal.signal(signal.SIGINT, leave)
    try:
        return keeper.run()
    finally:
        keeper.end()
        with suppress(RedisError):  # it expires anyway
            store().delete(state_key(keeper.service))


if __name__ == "__main__":
    sys.exit(main())
