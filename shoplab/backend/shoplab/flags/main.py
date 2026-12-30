"""Bug flag service: one switch per planted bug, stored in Redis. It also resets the shop.

It is deliberately left out of telemetry. See shoplab/common/flags.py.
"""

from functools import cache

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from redis import Redis

from shoplab.common import settings
from shoplab.flags import control
from shoplab.flags.registry import FLAGS, Flag

KEY = "shoplab:flags:on"  # a Redis set of the IDs that are on

app = FastAPI(
    title="ShopLab bug flags",
    # FastAPI has telemetry of its own, on by default.
    telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
)
app.include_router(control.router)


class FlagState(BaseModel):
    id: str
    description: str
    planted: bool
    enabled: bool


class FlagUpdate(BaseModel):
    enabled: bool


@cache
def store() -> Redis:
    return Redis.from_url(settings.REDIS_URL, decode_responses=True)


def _state(flag: Flag, enabled: bool) -> FlagState:
    return FlagState(
        id=flag.id, description=flag.description, planted=flag.planted, enabled=enabled
    )


def _find(flag_id: str) -> Flag:
    if flag_id not in FLAGS:
        raise HTTPException(404, f"No flag {flag_id}")
    return FLAGS[flag_id]


@app.get("/healthz")
def healthz() -> dict[str, str]:
    store().ping()
    return {"status": "ok"}


@app.get("/flags")
def list_flags() -> list[FlagState]:
    on = store().smembers(KEY)
    return [_state(flag, flag.id in on) for flag in FLAGS.values()]


@app.get("/flags/{flag_id}")
def get_flag(flag_id: str) -> FlagState:
    return _state(_find(flag_id), bool(store().sismember(KEY, flag_id)))


@app.put("/flags/{flag_id}")
def set_flag(flag_id: str, update: FlagUpdate) -> FlagState:
    flag = _find(flag_id)
    if update.enabled and not flag.planted:
        raise HTTPException(409, f"{flag_id} is not planted yet, so it can't be switched on")
    if update.enabled:
        store().sadd(KEY, flag_id)
    else:
        store().srem(KEY, flag_id)
    return _state(flag, update.enabled)


@app.post("/flags/reset")
def reset() -> list[FlagState]:
    store().delete(KEY)
    return list_flags()
