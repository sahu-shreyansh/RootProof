"""On the running stack: two resets give identical data, whatever happened before them.

The second reset runs with the orders worker stopped. Everything in the shop's data is lost.
"""

import subprocess
import sys
import uuid

import httpx

from rootproof.connectors.shoplab_environment import ShopLabEnvironment

API, PAYMENTS, FLAGS = (f"http://localhost:{port}" for port in (8000, 8001, 8002))


def dirty(quantity: int) -> None:
    with httpx.Client(base_url=API, timeout=20) as shop:
        account = {"email": f"{uuid.uuid4().hex}@shoplab.test", "password": "long-enough"}
        shop.post("/users", json=account | {"name": "Reset Check"}).raise_for_status()
        shop.put("/cart/items/p_mug", json={"quantity": quantity}).raise_for_status()
        order = {"shipping_name": "Reset Check", "shipping_address": "12 Lake Road, Pune"}
        shop.post("/orders", json=order).raise_for_status()
    httpx.put(f"{FLAGS}/flags/B000", json={"enabled": True}).raise_for_status()
    httpx.put(f"{PAYMENTS}/config", json={"mode": "decline"}).raise_for_status()


def reset(environment: ShopLabEnvironment) -> dict[str, str]:
    with environment.run() as run:
        run.reset()
        return environment.fingerprint()


def expect(what: str, true: bool) -> None:
    print(f"{'ok  ' if true else 'FAIL'}  {what}")
    if not true:
        sys.exit(1)


def main() -> None:
    environment = ShopLabEnvironment()
    reset(environment)  # payments back to succeeding
    dirty(2)
    expect("the shop's data changed", environment.fingerprint() != (first := reset(environment)))
    subprocess.run(["docker", "compose", "stop", "worker"], check=True, capture_output=True)
    try:
        dirty(3)  # its order waits in the queue
        second = reset(environment)
        expect("reset works with the worker stopped", True)
    finally:
        command = ["docker", "compose", "up", "-d", "--wait", "worker"]
        subprocess.run(command, check=True, capture_output=True)
    for part in first:
        expect(f"identical: {part}", first[part] == second.get(part))


if __name__ == "__main__":
    main()
