"""The tools for reproducing a failure. A case's scenario is read here, and goes nowhere else."""

from collections.abc import Mapping
from typing import Any

from rootproof.core.cases.base import CaseContext, Refused, Tool, check_not_stopped, text
from rootproof.core.cases.findings import refresh
from rootproof.core.reproduce.assertions import AMOUNT_FAILURES, SETTINGS, STATUSES, Assertion
from rootproof.core.reproduce.runner import Journey, run_journey
from rootproof.core.reproduce.testbed import Testbed

# Said in place of the environment's own words, which can tell what the scenario holds.
NOT_SET_UP = "the environment could not be set up: check that it is running and not in use"


def _values(listed: Any) -> Any:
    if isinstance(listed, range):
        return {"from": listed.start, "to": listed.stop - 1}
    return list(listed)


def _check(journey: Journey, check: str, of: str | None) -> dict[str, Any]:
    listed: dict[str, Any] = {"check": check} | ({"of": of} if of else {})
    if check == "order_status":
        listed["expect_for_payment"] = dict(journey.statuses)
    return listed


def _list(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    journeys = [
        {
            "name": journey.name,
            "params": {name: _values(listed) for name, listed in journey.allowed.items()},
            "checks": [_check(journey, check, of) for check, of in sorted(journey.checks, key=str)],
        }
        for journey in case.testbed.journeys.values()
    ]
    assertions = {
        check: {"needs": sorted(needed), "may_have": sorted(optional)}
        for check, (needed, optional) in SETTINGS.items()
    }
    values = {"expect": STATUSES, "order_status fails_when": STATUSES}
    values["amount_equals fails_when"] = AMOUNT_FAILURES
    return {"journeys": journeys, "assertions": assertions, "values": values}, None


def _validate(testbed: Testbed | None, args: Mapping[str, Any]) -> str | None:
    try:
        journey = testbed.journeys[args["journey"]]
        values = journey.values(args["params"])
        journey.takes(Assertion.parse(args["assertion"]), values)
    except (KeyError, TypeError, ValueError):
        return (
            "the journey, params or assertion are not ones journey_list offers: an order's expected"
            " status goes with its payment outcome, and within_s is 30 to 120"
        )
    return None


def _run(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    testbed, store = case.testbed, case.store
    journey = testbed.journeys[args["journey"]]
    assertion = Assertion.parse(args["assertion"])
    result = run_journey(
        journey,
        testbed.environment,
        testbed.browser,
        args["params"],
        wait_s=testbed.wait_s,
        assertion=assertion,
        scenario=store.scenario(case.case_id),
        stopped=lambda: store.status(case.case_id) == "stopped",
        limit_s=testbed.run_limit_s,
        report=case.report,
    )
    store.add_waited(case.case_id, result.waited_s)
    # Its requests are kept as a test run's even when nothing else is, or they would later pass
    # for the reporter's own.
    requests = [
        {
            "request_id": r["request_id"],
            "user_id": result.params.get("account"),
            "order_id": result.order_id if r["submitted_order"] else None,
            "environment": result.environment,
        }
        for r in result.requests
        if r["request_id"]
    ]
    try:
        return _record(case, args, result, requests)
    except Refused:
        store.add_requests(case.case_id, [r | {"run_id": "discarded"} for r in requests])
        raise


def _record(case: CaseContext, args: Mapping[str, Any], result, requests) -> tuple[dict, str]:
    journey, store = case.testbed.journeys[args["journey"]], case.store
    with store.locked(case.case_id) as locked:
        check_not_stopped(locked.status)
        if result.environment is None:  # nothing was run, so there is nothing to keep
            return {"result": "error", "reason": NOT_SET_UP}, "error"
        test_id = locked.save_test(journey.name, result.params, args["assertion"])
        submitted = [r for r in result.requests if r["submitted_order"]]
        run_id = locked.add_run(
            summary=f"{journey.name} on {result.params['device']}: {result.result}",
            content={
                "test_id": test_id,
                "journey": journey.name,
                "params": result.params,
                "result": result.result,
                "reason": result.reason,
                "order_id": result.order_id,
                "readings": result.readings,
                "requests": result.requests,
            },
            app_version=result.app_version,
            environment=result.environment,
            fixture=result.params.get("account") or "no account",
            assertion=args["assertion"],
            request_id=submitted[0]["request_id"] if submitted else None,
        )
        locked.add_requests([r | {"run_id": run_id} for r in requests])
        refresh(locked)
    return {
        "test_id": test_id,
        "run_id": run_id,
        "result": result.result,
        "reason": result.reason,
        "request_ids": [r["request_id"] for r in result.requests],
        "evidence_ids": [run_id],
    }, run_id


TOOLS = (
    Tool("journey_list", "The journeys, their parameters and the assertions they check.", _list),
    Tool(
        "journey_run",
        "Run a journey in the test shop from a reset, and check one assertion. Only `fail` "
        "reproduces the failure; `error` means the run broke. It can take a few minutes.",
        _run,
        inputs={
            "journey": text("A journey from journey_list", 100),
            "params": {"type": "object", "maxProperties": 10},
            "assertion": {"type": "object", "maxProperties": 5},
        },
        required=("journey", "params", "assertion"),
        states=frozenset({"investigating"}),
        validate=_validate,
        browser_step=True,
    ),
)
