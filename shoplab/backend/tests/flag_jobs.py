"""A job that reads a flag, for the worker tests. Shaped like the orders jobs."""

from shoplab.common import flags, telemetry


def confirm_with_check(order_id: str, carrier: dict[str, str]) -> None:
    with telemetry.continue_trace("orders confirm", carrier):
        flags.is_on("B000")
