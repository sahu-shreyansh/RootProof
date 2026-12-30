"""What should happen, and what failure the customer saw.

Each check is judged from what a journey observed. A verdict is a pass, or a fail that saw the
named failure. Anything else raises ValueError, and the run ends in error: a result that is
merely wrong is not the failure that was reported.
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from typing import Any

STATUSES = ("pending", "confirmed", "payment_failed", "cancelled")
AMOUNT_FAILURES = ("undiscounted", "wrong_amount")
WAIT_S = (30, 120)  # how long an order's status may be given
# The settings each check takes. Those in the second set may be left out.
SETTINGS = {
    "order_status": ({"expect", "fails_when"}, {"within_s"}),
    "order_created": (set(), set()),
    "element_enabled": ({"of"}, set()),
    "amount_equals": ({"of", "fails_when"}, set()),
}


@dataclass(frozen=True)
class Assertion:
    check: str
    of: str | None = None
    expect: str | None = None
    fails_when: str | None = None
    within_s: float = 60

    @classmethod
    def parse(cls, given: Mapping[str, Any]) -> "Assertion":
        if not isinstance(given, Mapping) or given.get("check") not in SETTINGS:
            raise ValueError(f"check must be one of: {', '.join(SETTINGS)}")
        check = given["check"]
        needed, optional = SETTINGS[check]
        settings = set(given) - {"check"}
        if not needed <= settings <= needed | optional:
            raise ValueError(f"{check} takes: {', '.join(sorted(needed | optional)) or 'nothing'}")
        assert set(given) <= {f.name for f in fields(cls)}  # noqa: S101
        assertion = cls(**given)
        if check == "order_status":
            statuses = (assertion.expect, assertion.fails_when)
            if not set(statuses) <= set(STATUSES) or len(set(statuses)) != 2:
                raise ValueError(f"expect and fails_when are two of: {', '.join(STATUSES)}")
            shortest, longest = WAIT_S
            wait = assertion.within_s
            # Shorter and a healthy shop looks broken. NaN is in no range.
            if type(wait) not in (int, float) or not shortest <= wait <= longest:
                raise ValueError(f"within_s is a number of seconds from {shortest} to {longest}")
        if check == "amount_equals" and assertion.fails_when not in AMOUNT_FAILURES:
            raise ValueError(f"fails_when is one of: {', '.join(AMOUNT_FAILURES)}")
        return assertion


@dataclass(frozen=True)
class Verdict:
    passed: bool
    saw: str  # reported when it fails, so no personal data


def judge_amount(assertion: Assertion, shown: int, right: int, undiscounted: int) -> Verdict:
    """Amounts are in paise."""
    saw = f"the {assertion.of} was {shown} paise, and should be {right}"
    if assertion.fails_when == "undiscounted":
        if right == undiscounted:
            raise ValueError("no discount applies here, so an undiscounted total can't be told")
        if shown not in (right, undiscounted):
            raise ValueError(f"{saw}, which is not the undiscounted {undiscounted} either")
    return Verdict(shown == right, saw)


def judge_enabled(assertion: Assertion, enabled: bool) -> Verdict:
    return Verdict(enabled, f'the "{assertion.of}" button was disabled')


def judge_created(assertion: Assertion, orders: int, answer: str = "") -> Verdict:
    return Verdict(orders > 0, f"{answer or 'the order was submitted'} and no order exists")


def judge_status(
    assertion: Assertion,
    read: Callable[[], str],
    pause: Callable[[float], None],
    reload: Callable[[], None],
    clock: Callable[[], float] = time.monotonic,
) -> Verdict:
    """Pass as soon as the expected status shows. Fail only if the named one outlasts the wait."""
    deadline = clock() + assertion.within_s
    reloaded = False
    while True:
        status = read()
        saw = f"the order showed {status} after {assertion.within_s:g} s"
        if status == assertion.expect:
            return Verdict(True, saw)
        if status not in (assertion.fails_when, "pending"):
            raise ValueError(f"the order showed {status}, which is neither of those asked about")
        if clock() >= deadline:
            if not reloaded:
                reload()  # the page may be asking less often by now
                reloaded = True
                continue
            if status != assertion.fails_when:
                raise ValueError(f"the order still showed {status} after the wait")
            return Verdict(False, saw)
        pause(1)
