"""End-to-end check of the running stack: ``make smoke``.

Buys something through the real API, forces a payment timeout, switches a flag, then
checks that the purchase is one trace in Tempo with matching logs in Loki.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

API = "http://localhost:8000"
PAYMENTS = "http://localhost:8001"
FLAGS = "http://localhost:8002"
TEMPO = "http://localhost:3200"
LOKI = "http://localhost:3100"

opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(CookieJar())
)


def call(method: str, url: str, body: dict | None = None):
    """Return (status, headers, JSON body)."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"}, method=method)
    try:
        response = opener.open(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    return response.status, response.headers, json.loads(response.read() or "null")


def wait_for(what: str, check, seconds: int = 30):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if result := check():
            print(f"ok    {what}")
            return result
        time.sleep(1)
    raise SystemExit(f"FAIL  {what} (waited {seconds} s)")


def expect(what: str, condition: bool) -> None:
    if not condition:
        raise SystemExit(f"FAIL  {what}")
    print(f"ok    {what}")


def checkout():
    call("PUT", f"{API}/cart/items/p_mug", {"quantity": 1})
    body = {"shipping_name": "Asha Rao", "shipping_address": "12 Lake Road, Pune"}
    return call("POST", f"{API}/orders", body)


def spans_of(request_id: str) -> list[tuple[str, str, dict]]:
    """(service, span name, resource attributes) for the one trace with this request ID."""
    query = urllib.parse.urlencode({"q": f'{{ span.request.id = "{request_id}" }}'})
    traces = call("GET", f"{TEMPO}/api/search?{query}")[2].get("traces") or []
    if len(traces) != 1:
        return []
    trace = call("GET", f"{TEMPO}/api/v2/traces/{traces[0]['traceID']}")[2]["trace"]
    found = []
    for resource in trace["resourceSpans"]:
        attributes = {
            a["key"]: a["value"].get("stringValue") for a in resource["resource"]["attributes"]
        }
        for scope in resource["scopeSpans"]:
            found += [(attributes["service.name"], s["name"], attributes) for s in scope["spans"]]
    return found


def logs_of(request_id: str) -> list[dict]:
    query = f'{{service_namespace="shoplab"}} | request_id = "{request_id}"'
    url = f"{LOKI}/loki/api/v1/query_range?{urllib.parse.urlencode({'query': query})}"
    return [s["stream"] for s in call("GET", url)[2]["data"]["result"]]


def main() -> None:
    call("POST", f"{PAYMENTS}/config/reset")
    call("POST", f"{FLAGS}/flags/reset")
    signed_in = {"email": "asha@shoplab.test", "password": "shoplab-demo"}
    expect("sign in", call("POST", f"{API}/sessions", signed_in)[0] == 200)

    status, headers, order = checkout()
    expect("checkout", status == 201 and order["payment_status"] == "paid")
    wait_for(
        "order goes from pending to confirmed",
        lambda: call("GET", f"{API}/orders/{order['id']}")[2]["status"] == "confirmed",
    )

    request_id = headers["X-Request-ID"]
    services = {"shoplab-api", "shoplab-payments", "shoplab-worker"}
    spans = wait_for(
        "one trace covers the API, payments and worker",
        lambda: (s := spans_of(request_id)) and services <= {x[0] for x in s} and s,
        60,
    )
    expect("release version on every span", all(s[2].get("service.version") for s in spans))
    logs = wait_for(
        "logs from all three match the request ID",
        lambda: (r := logs_of(request_id)) and services <= {x["service_name"] for x in r} and r,
        60,
    )
    expect("release version on every log line", all(x.get("release") for x in logs))

    call("PUT", f"{PAYMENTS}/config", {"mode": "timeout"})
    try:
        started = time.monotonic()
        status, _, body = checkout()
        print(f"      forced timeout: HTTP {status} after {time.monotonic() - started:.1f} s")
        expect("forced payment timeout fails the order", status == 502)
    finally:
        call("POST", f"{PAYMENTS}/config/reset")

    def notice():
        return call("GET", f"{API}/storefront")[2]["notice"]

    expect("flag off", notice() is None)
    call("PUT", f"{FLAGS}/flags/B000", {"enabled": True})
    expect("flag on changes the next request", notice() is not None)
    call("POST", f"{FLAGS}/flags/reset")


if __name__ == "__main__":
    main()
