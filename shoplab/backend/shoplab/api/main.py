"""ShopLab API."""

from fastapi import FastAPI

from shoplab.api import auth, cart, catalog, orders
from shoplab.common import db, settings, telemetry

telemetry.setup("shoplab-api")
app = FastAPI(title="ShopLab API", version=settings.RELEASE_VERSION)
for module in (auth, catalog, cart, orders):
    app.include_router(module.router)
telemetry.instrument_app(app, edge=True)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    with db.transaction() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "release": settings.RELEASE_VERSION}
