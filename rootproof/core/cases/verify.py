"""`cause_verify`: the saved test with the suspected cause on, off and on again. No AI.

The answer never says which switches exist or names one. A cause is never switched on that the
case's scenario does not have on, and the scenario is put back however the runs end.
"""

import logging
import time
from collections.abc import Mapping
from contextlib import contextmanager, suppress
from typing import Any

from rootproof.connectors.case_store import LockedCase
from rootproof.connectors.test_environment import EnvironmentFailure, Scenario
from rootproof.core.cases.base import CaseContext, Refused, Tool, check_not_stopped, text
from rootproof.core.cases.findings import refresh
from rootproof.core.cases.runs import NOT_SET_UP, record_run, requests_of, save_discarded
from rootproof.core.reproduce.assertions import Assertion
from rootproof.core.reproduce.runner import run_journey

METHODS = ("switch", "candidate_fix")
_RECOVERY_WAIT_S = 10

log = logging.getLogger("rootproof.verify")


def decide(was_on: bool, results: list[str]) -> str:
    """The design's table. ``results`` are those of the runs made, in order.

    With the cause on there are three: on, off, on. With it already off there are two.
    """
    if "error" in results or len(results) != (3 if was_on else 2):
        return "could_not_test"
    if results[1 if was_on else 0] == "fail":
        return "ruled_out"
    if was_on and results == ["fail", "pass", "fail"]:
        return "verified"
    return "could_not_test"


def _why_not(case: LockedCase, args: Mapping[str, Any]) -> Refused | None:
    """Whether the call may use an attempt."""
    if case.attempts_left <= 0:
        return Refused("budget_exhausted", "the case has no verification attempts left")
    hypothesis = next(h for h in case.hypotheses() if h["id"] == args["hypothesis_id"])
    if hypothesis["status"] in ("withdrawn", "ruled_out"):
        return Refused("invalid", f"the hypothesis is {hypothesis['status']}")
    if not hypothesis["suspect"]:
        return Refused("invalid", "the hypothesis has no suspect")
    if not hypothesis["evidence_ids"]:
        return Refused("invalid", "the hypothesis has no supporting evidence")
    test = args["test_id"]
    if not any(f["result"] == "fail" and f["test_id"] == test for f in case.facts()):
        return Refused("invalid", "that test has not reproduced the failure")
    return None


class _Held:
    """A turn with the environment that all the runs of one verification share."""

    def __init__(self, turn) -> None:
        self.turn = turn

    @contextmanager
    def run(self, wait_s: float = 180):
        yield self.turn


def _verify(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    store, testbed = case.store, case.testbed
    with store.verification(case.case_id) as alive:
        if alive is None:
            raise Refused("invalid", "another verification is running: try again when it ends")
        try:
            asked = time.monotonic()
            with testbed.environment.run(wait_s=testbed.wait_s) as turn:
                store.add_waited(case.case_id, time.monotonic() - asked)
                return _attempt(case, args, turn, alive)
        except EnvironmentFailure:
            raise Refused("unavailable", NOT_SET_UP) from None


def _attempt(case: CaseContext, args: Mapping[str, Any], turn, alive) -> tuple[dict, str]:
    store, testbed = case.store, case.testbed
    with store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        if locked.status != "investigating":
            raise Refused("wrong_state", f"cause_verify is not allowed while {locked.status}")
        if refused := _why_not(locked, args):
            raise refused
        hypothesis = next(h for h in locked.hypotheses() if h["id"] == args["hypothesis_id"])
        test = locked.saved_test(args["test_id"])
        locked.count_attempt()
        locked.move("verifying")
        left = locked.attempts_left

    result, runs = "could_not_test", []
    try:
        scenario = store.scenario(case.case_id)
        off = None
        if args.get("method", "switch") == "switch" and testbed.switches:
            off = testbed.switches.without(hypothesis["suspect"], scenario)
        if off is not None:
            was_on = off != scenario
            plan = [scenario, off, scenario] if was_on else [scenario, scenario]
            results = _runs(case, turn, test, hypothesis["id"], plan, runs)
            result = decide(was_on, results)
        if not alive():  # someone else may have reset the case, so nothing is concluded
            result = "could_not_test"
        _conclude(case, hypothesis, test, result, runs)
    finally:
        with store.locked(case.case_id) as locked:
            if locked.status == "verifying":
                locked.move("investigating")

    ids = [run_id for run_id, _ in runs]
    answer = {"result": result, "run_ids": ids, "evidence_ids": ids, "attempts_left": left}
    return answer, ",".join([result, *ids])


def _runs(
    case: CaseContext,
    turn,
    test: Mapping[str, Any],
    hypothesis_id: str,
    plan: list[Scenario],
    runs: list[tuple[str, Any]],
) -> list[str]:
    """Run the saved test once for each scenario, stopping at an error."""
    store, testbed = case.store, case.testbed
    journey = testbed.journeys[test["journey"]]
    assertion = Assertion.parse(test["assertion"])
    changed = False  # whether the environment is left without the case's scenario
    results = []
    try:
        for number, scenario in enumerate(plan, start=1):
            started = time.monotonic()
            changed = scenario != plan[0]
            result = run_journey(
                journey,
                _Held(turn),
                testbed.browser,
                test["params"],
                assertion=assertion,
                scenario=scenario,
                stopped=lambda: store.status(case.case_id) == "stopped",
                limit_s=testbed.run_limit_s,
                report=lambda step, number=number: case.report(f"run {number}: {step}"),
            )
            # The runs are not counted against the case's minutes: the attempts bound them, and
            # a case that spends its minutes here could no longer be challenged or answered.
            store.add_waited(case.case_id, time.monotonic() - started)
            try:
                run_id = _record(case, test, result, hypothesis_id, number)
            except Refused:
                save_discarded(store, case.case_id, result)
                raise
            results.append(result.result)
            if run_id is None:
                break
            runs.append((run_id, result))
            if result.result == "error":
                break
    finally:
        if changed:
            try:
                turn.reset(plan[0])
            except EnvironmentFailure as failure:
                log.error("the environment could not be put back: %s", type(failure).__name__)
    return results


def _record(case: CaseContext, test, result, hypothesis_id: str, number: int) -> str | None:
    with case.store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        if result.environment is None:
            return None
        extra = {"verification": {"hypothesis_id": hypothesis_id, "run": number}}
        run_id = record_run(locked, test, result, extra)
        locked.add_requests([r | {"run_id": run_id} for r in requests_of(result)])
        refresh(locked)
    return run_id


def _conclude(case: CaseContext, tested: Mapping, test, result: str, runs: list) -> None:
    with case.store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        now = next(h for h in locked.hypotheses() if h["id"] == tested["id"])
        # A claim reworded or withdrawn while the runs were going is not the one that was tested.
        if now["suspect"] != tested["suspect"] or now["status"] == "withdrawn":
            return
        if result == "verified":
            last = runs[-1][1]
            seen = {
                "test_id": test["id"],
                "environment": last.environment,
                "app_version": last.app_version,
                "run_ids": [run_id for run_id, _ in runs],
            }
            locked.change_hypothesis(now["id"], {"status": "verified", "verification": seen})
        elif result == "ruled_out":
            locked.change_hypothesis(now["id"], {"status": "ruled_out", "verification": None})
        refresh(locked)


def recover(case: CaseContext) -> None:
    """Take a case out of ``verifying`` if the server that was verifying it has died.

    The attempt stays used. A verification that is still running is left alone.
    """
    store, testbed = case.store, case.testbed
    with store.abandoned(case.case_id) as nobody_has_it:
        if not nobody_has_it:
            return
        with store.locked(case.case_id) as locked:
            if locked.status != "verifying":
                return
            locked.move("investigating")
        if testbed:
            # It may have died with the cause switched off. A run in progress resets anyway.
            environment = testbed.environment
            with suppress(EnvironmentFailure), environment.run(wait_s=_RECOVERY_WAIT_S) as turn:
                turn.reset(store.scenario(case.case_id))


TOOLS = (
    Tool(
        "cause_verify",
        "Test whether a suspected cause is the cause: run a saved test that failed with the "
        "cause on, off and on again. Takes a few minutes and uses one of 3 attempts.",
        _verify,
        inputs={
            "hypothesis_id": text("A hypothesis with a suspect and evidence", 100),
            "test_id": text("A saved test of this case that failed", 100),
            "method": {"type": "string", "enum": list(METHODS)},
        },
        required=("hypothesis_id", "test_id"),
        states=frozenset({"investigating"}),
        owns={"hypothesis_id": "hypothesis", "test_id": "test"},
        precheck=_why_not,
    ),
)
