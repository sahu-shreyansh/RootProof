"""ShopLab as a test environment, through its control service.

This runs on Rootproof's server side. The browser that drives the shop must never call it.
"""

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress

import httpx

from rootproof.connectors.test_environment import (
    EnvironmentFailure,
    ResetDone,
    RunLockBusy,
    RunLockLost,
    Scenario,
)

URL = os.environ.get("SHOPLAB_CONTROL_URL") or "http://localhost:8002"
STOPPABLE = ("worker",)  # the services that a scenario can stop


class _Run:
    def __init__(self, client: httpx.Client, token: str, ttl_s: float) -> None:
        self.client = client
        self.token = token
        self.ttl_s = ttl_s
        self.lost = threading.Event()
        self.done = threading.Event()

    def keep(self, every_s: float) -> None:
        """Renew the lock until the run ends. Runs in a thread of its own."""
        renewed = time.monotonic()
        while not self.done.wait(every_s):
            try:
                response = self.client.put(f"/run-lock/{self.token}")
                if response.status_code == 409:
                    self.lost.set()
                    return
                response.raise_for_status()
                renewed = time.monotonic()
            except httpx.HTTPError:
                # One failed renewal is fine; going without for a whole lifetime is not.
                if time.monotonic() - renewed > self.ttl_s:
                    self.lost.set()
                    return

    def check(self) -> None:
        if not self.lost.is_set():
            response = _ask(self.client, "PUT", f"/run-lock/{self.token}", accept=(409,))
            if response.status_code == 409:
                self.lost.set()
        if self.lost.is_set():
            raise RunLockLost("the run lock was lost")

    def reset(self, scenario: Scenario = Scenario(), payment: str = "succeed") -> ResetDone:
        self.check()
        body = {
            "token": self.token,
            "scenario": {"flags": sorted(scenario.flags), "stopped": sorted(scenario.stopped)},
            "payment": payment,
        }
        return ResetDone(**_ask(self.client, "POST", "/reset", json=body).json())


def _ask(
    client: httpx.Client, method: str, path: str, accept: tuple[int, ...] = (), **options
) -> httpx.Response:
    try:
        response = client.request(method, path, **options)
        if response.status_code not in accept:
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        try:
            detail = error.response.json()["detail"]
        except (ValueError, KeyError):
            detail = f"HTTP {error.response.status_code}"
        raise EnvironmentFailure(str(detail)) from None
    except httpx.HTTPError as error:
        raise EnvironmentFailure(f"can't reach ShopLab: {type(error).__name__}") from None
    return response


class ShopLabEnvironment:
    def __init__(
        self, url: str = URL, client: httpx.Client | None = None, renew_every_s: float = 10
    ) -> None:
        # A reset may wait 30 s for a running job.
        self.client = client or httpx.Client(base_url=url, timeout=90)
        self.renew_every_s = renew_every_s

    def _take_lock(self, wait_s: float) -> dict:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                response = self.client.post("/run-lock")
                if response.status_code != 409:
                    return response.raise_for_status().json()
            except httpx.HTTPError as error:
                raise EnvironmentFailure(f"can't reach ShopLab: {type(error).__name__}") from None
            if time.monotonic() >= deadline:
                raise RunLockBusy("another run holds the lock")
            time.sleep(min(1.0, max(deadline - time.monotonic(), 0.05)))

    @contextmanager
    def run(self, wait_s: float = 180) -> Iterator[_Run]:
        lease = self._take_lock(wait_s)
        run = _Run(self.client, lease["token"], lease["ttl_s"])
        keeper = threading.Thread(target=run.keep, args=(self.renew_every_s,), daemon=True)
        keeper.start()
        try:
            yield run
        finally:
            run.done.set()
            keeper.join()
            with suppress(httpx.HTTPError):  # a lock that isn't released expires by itself
                self.client.delete(f"/run-lock/{run.token}")

    def fingerprint(self) -> dict[str, str]:
        return _ask(self.client, "GET", "/fingerprint").json()
