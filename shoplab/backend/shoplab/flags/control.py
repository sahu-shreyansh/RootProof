"""Puts the shop back to its starting data, one run at a time.

Only Rootproof's server side calls this, never a browser. It is part of the flag service, so it
sends no telemetry: nothing an investigator reads shows that a run was set up.
"""

import hashlib
import json
import logging
import time
import uuid
from functools import cache
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from psycopg import sql
from pydantic import BaseModel
from redis import Redis
from rq import suspension

from shoplab.common import db, seed, settings
from shoplab.common.queue import worker_is_alive
from shoplab.flags.keeper import drop_jobs, queue_keys, state_key, stop_key
from shoplab.flags.registry import FLAGS

LOCK_KEY = "shoplab:control:lock"
LOCK_TTL_S = 30.0
# How long a reset waits for the job a worker is running.
JOB_WAIT_S = 30.0
# How long a reset waits for a service to stop or start.
SERVICE_WAIT_S = 30.0
# What a scenario can stop: the services that run under keeper.py.
SERVICES = ("worker",)

# The lock comes first, then the stops that the run holding it has made. They live and go together,
# so a service is never left stopped by a run that has ended, or by one whose server died.
_RENEW = """if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
for _, key in ipairs(KEYS) do
    if redis.call('get', key) == ARGV[1] then redis.call('pexpire', key, ARGV[2]) end
end
return 1"""
_RELEASE = """if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end
for _, key in ipairs(KEYS) do
    if redis.call('get', key) == ARGV[1] then redis.call('del', key) end
end
return 1"""

log = logging.getLogger("shoplab.control")
router = APIRouter()


class Lease(BaseModel):
    token: str
    ttl_s: float


class Scenario(BaseModel):
    flags: list[str] = []
    stopped: list[str] = []


class Reset(BaseModel):
    token: str
    scenario: Scenario = Scenario()
    payment: Literal["succeed", "decline", "error", "timeout"] = "succeed"


class Done(BaseModel):
    environment: str
    app_version: str


class ResetFailed(RuntimeError):
    pass


@cache
def store() -> Redis:
    return Redis.from_url(settings.REDIS_URL, decode_responses=True)


@cache
def _payments() -> httpx.Client:
    return httpx.Client(base_url=settings.PAYMENTS_URL, timeout=5)


def _held_keys() -> list[str]:
    return [LOCK_KEY, *map(stop_key, SERVICES)]


def _renew(token: str) -> bool:
    keys = _held_keys()
    return bool(store().eval(_RENEW, len(keys), *keys, token, int(LOCK_TTL_S * 1000)))


@router.post("/run-lock", status_code=201)
def take_lock() -> Lease:
    token = uuid.uuid4().hex
    if not store().set(LOCK_KEY, token, nx=True, px=int(LOCK_TTL_S * 1000)):
        raise HTTPException(409, "another run holds the lock")
    return Lease(token=token, ttl_s=LOCK_TTL_S)


@router.put("/run-lock/{token}", status_code=204)
def renew_lock(token: str) -> None:
    if not _renew(token):
        raise HTTPException(409, "this run no longer holds the lock")


@router.delete("/run-lock/{token}", status_code=204)
def release_lock(token: str) -> None:
    for service in SERVICES:
        if store().get(stop_key(service)) == token:
            drop_jobs(service)  # before the service is back, and before anyone can order again
    keys = _held_keys()
    store().eval(_RELEASE, len(keys), *keys, token)


def _running_jobs() -> list[str]:
    """Started jobs whose worker is still alive. A dead worker's job stays marked as started."""
    running = []
    for key in store().scan_iter("rq:wip:*"):
        for entry in store().zrange(key, 0, -1):
            job = entry.split(":")[0]
            worker = store().hget(f"rq:job:{job}", "worker_name")
            if worker and worker_is_alive(store(), worker):
                running.append(job)
    return running


def _wait_for_jobs(token: str) -> None:
    """The queue is suspended, so a worker takes no new job once its own is done."""
    deadline = time.monotonic() + JOB_WAIT_S
    idle = 0
    # Twice in a row: a worker may have taken a job and not yet marked it as started.
    while idle < 2:
        idle = 0 if _running_jobs() else idle + 1
        if idle < 2:
            if time.monotonic() > deadline:
                raise ResetFailed(f"a job did not finish within {JOB_WAIT_S:.0f} s")
            _renew(token)
            time.sleep(0.5)


def _set_services(token: str, stopped: list[str]) -> None:
    """Stop these and start the others, and wait until it is so."""
    for service in SERVICES:
        if service in stopped:
            store().set(stop_key(service), token, px=int(LOCK_TTL_S * 1000))
        else:
            store().delete(stop_key(service))
    deadline = time.monotonic() + SERVICE_WAIT_S
    for service in SERVICES:
        wanted = "stopped" if service in stopped else "running"
        # None: no keeper runs it here, so there is nothing to wait for.
        while (state := store().get(state_key(service))) not in (wanted, None):
            if time.monotonic() > deadline:
                raise ResetFailed(f"a service was not {wanted} within {SERVICE_WAIT_S:.0f} s")
            _renew(token)
            time.sleep(0.1)
        if state is None and service in stopped:
            raise ResetFailed("a service can't be stopped here")


def _tables(conn) -> list[str]:
    rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
    return [row["tablename"] for row in rows.fetchall()]


def _restore_database() -> None:
    with db.transaction() as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        names = sql.SQL(", ").join(map(sql.Identifier, _tables(conn)))
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(names))
        seed.fill(conn)


@router.post("/reset")
def reset(request: Reset) -> Done:
    if not _renew(request.token):
        raise HTTPException(409, "this run does not hold the lock")
    flags, stopped = request.scenario.flags, request.scenario.stopped
    if not set(stopped) <= set(SERVICES):
        raise HTTPException(422, "the scenario names a service that can't be stopped")
    if not all(flag in FLAGS and FLAGS[flag].planted for flag in flags):
        # Not which one: the message reaches the result of a run.
        raise HTTPException(422, "the scenario names a flag that can't be switched on")
    try:
        _payments().get("/config/charges").raise_for_status()  # fail before changing anything
        if not all(store().exists(state_key(service)) for service in stopped):
            raise ResetFailed("a service can't be stopped here")
        # The expiry lets workers carry on even if this process dies before resuming them.
        suspension.suspend(store(), ttl=int(JOB_WAIT_S) + 90)
        try:
            _wait_for_jobs(request.token)
            _restore_database()
            if keys := queue_keys():
                store().delete(*keys)
            store().delete(_flags_key())
            if flags:
                store().sadd(_flags_key(), *flags)
            _set_services(request.token, stopped)
            _payments().post("/config/reset").raise_for_status()
            _payments().delete("/config/charges").raise_for_status()
            if "payment" in request.model_fields_set:
                _payments().put("/config", json={"mode": request.payment}).raise_for_status()
        finally:
            suspension.resume(store())
    except ResetFailed as error:
        raise HTTPException(503, str(error)) from None
    except Exception as error:
        log.exception("reset failed")
        raise HTTPException(503, f"reset failed: {type(error).__name__}") from None
    return Done(environment=settings.ENVIRONMENT, app_version=settings.RELEASE_VERSION)


def _flags_key() -> str:
    from shoplab.flags.main import KEY  # main includes this router

    return KEY


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@router.get("/fingerprint")
def fingerprint() -> dict[str, str]:
    """A digest of each part that a reset puts back. Equal digests mean identical data."""
    with db.transaction() as conn:
        parts = {}
        for table in _tables(conn):
            query = sql.SQL("SELECT t::text AS row FROM {} t ORDER BY 1")
            rows = conn.execute(query.format(sql.Identifier(table))).fetchall()
            parts[f"table:{table}"] = _digest([row["row"] for row in rows])
        counters = conn.execute(
            """SELECT sequencename, last_value FROM pg_sequences
               WHERE schemaname = 'public' ORDER BY 1"""
        ).fetchall()
    parts["counters"] = _digest(counters)
    parts["queue"] = _digest([queue_keys(), bool(store().exists(suspension.WORKERS_SUSPENDED))])
    parts["services"] = _digest([s for s in SERVICES if store().exists(stop_key(s))])
    parts["flags"] = _digest(sorted(store().smembers(_flags_key())))
    config = _payments().get("/config").raise_for_status().json()
    charges = _payments().get("/config/charges").raise_for_status().json()
    parts["payments"] = _digest([config, sorted(charges, key=lambda c: c["order_id"])])
    return parts
