"""The tools that reproduce a failure, against a real PostgreSQL and a shop that is pretended."""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import asyncio
import json
import threading
import time

import pytest
from mcp import Client
from test_mcp import (  # noqa: F401  (the fixtures)
    ASSERTION,
    DB,
    HYPOTHESIS,
    MASK,
    admin,
    app_url,
    call,
    clean_state,
    column,
    database,
    events,
    refused,
    slow_checks,
    status,
    store,
    used,
)
from test_runner import FakeBrowser, FakeEnvironment
from test_tables import set_scenario

from rootproof.apps import cli
from rootproof.connectors.browser import BrowserFailure
from rootproof.connectors.test_environment import EnvironmentFailure, RunLockLost
from rootproof.core.cases.findings import work_out
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits
from rootproof.core.reproduce.assertions import Verdict
from rootproof.core.reproduce.runner import Journey
from rootproof.core.reproduce.testbed import Testbed as Bed
from rootproof.journeys.shoplab import JOURNEYS
from rootproof.tools.server import build

RUN = {"journey": "checkout", "params": {"payment": "timeout"}, "assertion": ASSERTION}


def fails(page, values, progress):
    progress.step("place the order")
    progress.order_request_id = "r2"
    progress.conclude(Verdict(False, "the order stayed pending"))


def passes(page, values, progress):
    progress.step("place the order")
    progress.conclude(Verdict(True, "the payment failed, as it should"))


class Shop:
    """A testbed whose journey does what ``steps`` says."""

    def __init__(self, steps=fails, **failures):
        self.steps = steps
        self.environment = FakeEnvironment(**failures)
        self.browser = FakeBrowser()

    def testbed(self, **settings) -> Bed:
        allowed = {
            "account": ("u_asha",),
            "device": ("desktop", "mobile"),
            "payment": ("succeed", "timeout"),
        }
        checks = frozenset({("order_status", None)})
        statuses = {"succeed": "confirmed", "timeout": "payment_failed"}
        journey = Journey("checkout", allowed, lambda *a: self.steps(*a), checks, statuses)
        return Bed({"checkout": journey}, self.environment, self.browser, **settings)


def session(store, shop: Shop, case_id: str | None = None, settings=None, **limits) -> Gate:
    """A gate on a case that is being investigated."""
    gate = Gate(store, MASK, Limits(**limits), testbed=shop.testbed(**settings or {}))
    if case_id:
        call(gate, "case_open", case_id=case_id)
    else:
        call(gate, "case_create", text="My order stays pending")
        call(gate, "case_set_hypothesis", **HYPOTHESIS)
    return gate


def evidence(admin) -> list[tuple]:
    query = (
        "SELECT id, type, app_version, environment, fixture, captured_at, assertion, run_id,"
        " request_id, content FROM evidence ORDER BY captured_at"
    )
    return admin.execute(query).fetchall()


def findings(admin) -> dict:
    return column(admin, "SELECT findings FROM cases")[0] or {}


# What can be run


def test_the_journeys_are_listed_with_what_each_takes_and_checks(store):
    shop = Shop()
    gate = Gate(store, MASK, Limits(), testbed=Bed(JOURNEYS, shop.environment, shop.browser))
    call(gate, "case_create", text="It broke")

    listed = call(gate, "journey_list")

    checkout = next(j for j in listed["journeys"] if j["name"] == "checkout")
    assert [j["name"] for j in listed["journeys"]] == list(JOURNEYS)
    assert checkout["params"]["payment"] == ["succeed", "decline", "error", "timeout"]
    assert checkout["params"]["quantity"] == {"from": 1, "to": 99}
    assert "order_status" in [c["check"] for c in checkout["checks"]]
    assert {"check": "element_enabled", "of": "Place order"} in checkout["checks"]
    assert listed["assertions"]["order_status"] == {
        "needs": ["expect", "fails_when"],
        "may_have": ["within_s"],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"journey": "refund"},
        {"params": {"payment": "free"}},
        {"params": {"colour": "red"}},
        {"assertion": {"check": "order_created"}},
        {"assertion": {"check": "order_status", "expect": "lost", "fails_when": "pending"}},
        {"assertion": {}},
    ],
)
def test_only_listed_values_and_assertions_are_run(store, admin, change):
    shop = Shop()
    gate = session(store, shop)
    before = used(admin, gate.case_id)

    assert refused(gate, "journey_run", **RUN | change) == "invalid"
    assert used(admin, gate.case_id) == before and shop.environment.resets == []


# What a run leaves behind


def test_a_runs_evidence_is_filled_in_by_the_server(store, admin):
    gate = session(store, Shop())

    made = call(gate, "journey_run", **RUN)

    [row] = evidence(admin)
    (
        ev,
        kind,
        version,
        environment,
        fixture,
        captured_at,
        assertion,
        run_id,
        request_id,
        content,
    ) = row
    assert made["result"] == "fail" and made["reason"] == "the order stayed pending"
    assert made["run_id"] == run_id == ev and made["evidence_ids"] == [ev]
    assert made["request_ids"] == ["r1", "r2"]
    assert (kind, version, environment, fixture) == ("test_run", "9.9", "staging", "u_asha")
    assert captured_at and assertion == ASSERTION and request_id == "r2"
    assert content["test_id"] == made["test_id"] and content["result"] == "fail"
    assert events(admin, gate.case_id)[-1][2:5:2] == ("journey_run", ev)


@pytest.mark.parametrize(
    "field", ["run_id", "app_version", "environment", "fixture", "captured_at"]
)
def test_the_agent_cannot_fill_any_of_it_in(store, admin, field):
    gate = session(store, Shop())

    assert refused(gate, "journey_run", **RUN | {field: "mine"}) == "invalid"
    assert evidence(admin) == []


def test_the_same_journey_and_assertion_are_one_saved_test(store, admin):
    gate = session(store, Shop())

    first, again = call(gate, "journey_run", **RUN), call(gate, "journey_run", **RUN)
    other = call(
        gate, "journey_run", **RUN | {"params": {"payment": "timeout", "device": "mobile"}}
    )

    assert first["test_id"] == again["test_id"] != other["test_id"]
    assert first["run_id"] != again["run_id"]
    assert column(admin, "SELECT count(*) FROM saved_tests") == [2]


# Findings


def test_findings_follow_the_runs(store, admin):
    shop = Shop(steps=passes)
    gate = session(store, shop)
    assert findings(admin) == {}

    clean = call(gate, "journey_run", **RUN)
    assert findings(admin)["staging"] == {
        "reproduction": "not_reproduced",
        "cause": "none",
        "test_id": clean["test_id"],
        "app_version": "9.9",
    }

    shop.steps = fails
    failed = call(gate, "journey_run", **RUN)
    shop.steps = passes
    call(gate, "journey_run", **RUN | {"params": {"payment": "timeout", "device": "mobile"}})

    found = findings(admin)["staging"]
    assert (found["reproduction"], found["test_id"]) == ("reproduced", failed["test_id"])
    assert call(gate, "case_get")["findings"] == findings(admin)


def test_a_cause_is_likely_only_with_a_failed_run_and_another_cause(store, admin):
    shop = Shop(steps=passes)
    gate = session(store, shop)
    clean = call(gate, "journey_run", **RUN)["run_id"]
    other = [{"statement": "the queue is slow", "note": "nothing is queued"}]

    made = call(
        gate,
        "hypothesis_record",
        statement="the answer is lost",
        suspect={"service": "payments"},
        alternatives=other,
        evidence_ids=[clean],
    )
    assert made["status"] == "open" and findings(admin)["staging"]["cause"] == "none"

    shop.steps = fails
    failed = call(gate, "journey_run", **RUN)["run_id"]
    one = made["hypothesis_id"]
    changed = call(gate, "hypothesis_update", hypothesis_id=one, evidence_ids=[failed])
    assert changed["status"] == "supported"
    assert findings(admin)["staging"]["cause"] == "likely"
    assert findings(admin)["staging"]["hypothesis_id"] == one

    lone = call(gate, "hypothesis_update", hypothesis_id=one, alternatives=[])
    assert lone["status"] == "open" and findings(admin)["staging"]["cause"] == "none"
    call(gate, "hypothesis_update", hypothesis_id=one, alternatives=other)

    gone = call(gate, "hypothesis_withdraw", hypothesis_id=one, reason="not it after all")
    assert gone["status"] == "withdrawn" and findings(admin)["staging"]["cause"] == "none"
    assert "hypothesis_id" not in findings(admin)["staging"]
    assert refused(gate, "hypothesis_update", hypothesis_id=one, statement="again") == "invalid"
    assert refused(gate, "hypothesis_withdraw", hypothesis_id=one, reason="twice") == "invalid"


def test_the_agent_cannot_set_a_status(store):
    gate = session(store, Shop())

    assert refused(gate, "hypothesis_record", statement="x", status="verified") == "invalid"


@pytest.mark.parametrize(
    "suspect", [{"file": "a.py"}, {"file": "a.py", "function": "f", "line": 3}, {"service": " "}]
)
def test_a_suspect_is_a_function_or_a_service(store, suspect):
    gate = session(store, Shop())

    assert refused(gate, "hypothesis_record", statement="x", suspect=suspect) == "invalid"


def test_runs_in_one_environment_say_nothing_about_another():
    runs = [
        {"id": "1", "type": "test_run", "environment": "a", "result": "fail"},
        {"id": "2", "type": "test_run", "environment": "b", "result": "pass"},
        {"id": "3", "type": "test_run", "environment": "c", "result": "error"},
    ]
    runs = [run | {"test_id": "t", "app_version": "1"} for run in runs]

    found, _ = work_out(runs, [])

    assert {e: f["reproduction"] for e, f in found.items()} == {
        "a": "reproduced",
        "b": "not_reproduced",
    }


# A run that breaks


def _slow_then_fails(page, values, progress):
    time.sleep(0.3)
    fails(page, values, progress)


def _raises(page, values, progress):
    progress.step("pay")
    raise RuntimeError("the page said: Asha Rao")


BROKEN = {
    "the reset fails": {"reset_error": EnvironmentFailure("reset failed")},
    "the lock is lost after a failure": {"check_error": RunLockLost("the run lock was lost")},
    "the browser is away": {},
    "a step raises": {"steps": _raises},
    "nothing is checked": {"steps": lambda *a: None},
    "it takes too long": {"steps": _slow_then_fails},
}


@pytest.mark.parametrize("why", BROKEN)
def test_a_run_that_breaks_is_an_error_never_a_failure(store, admin, why):
    shop = Shop(**{"steps": fails} | BROKEN[why])
    if why == "the browser is away":
        shop.browser.error = BrowserFailure("can't reach the browser server")
    gate = session(store, shop, settings={"run_limit_s": 0.2})

    made = call(gate, "journey_run", **RUN)

    assert made["result"] == "error" and made["reason"]
    assert findings(admin) == {}
    assert [row[9]["result"] for row in evidence(admin)] in ([], ["error"])
    assert "Asha" not in json.dumps(made)


# The scenario


def everything_but_the_scenario(admin) -> str:
    stored = column(admin, "SELECT (to_jsonb(c) - 'scenario')::text FROM cases c")
    for table in ("events", "evidence", "hypotheses", "saved_tests", "signals"):
        stored += column(admin, f"SELECT t::text FROM {table} t")
    return "\n".join(stored)


def test_the_scenario_is_applied_and_shown_nowhere(store, admin, caplog):
    set_scenario(admin, {"flags": ["B999"], "stopped": ["worker"]})
    shop = Shop()
    gate = session(store, shop)
    seen = [gate.call("journey_run", RUN | {"agent_role": "lead"})]
    assert shop.environment.scenarios[-1].flags == {"B999"}
    assert shop.environment.scenarios[-1].stopped == {"worker"}

    # What the environment says about a scenario it can't apply must not come through.
    shop.environment.reset_error = EnvironmentFailure("unknown flag B999; can't stop worker")
    seen.append(gate.call("journey_run", RUN | {"agent_role": "lead"}))
    shop.environment.reset_error = RuntimeError("B999 worker")
    seen.append(gate.call("journey_run", RUN | {"agent_role": "lead"}))

    real = store.scenario

    def fail(case_id):
        raise KeyError(real(case_id))

    store.scenario = fail
    seen.append(gate.call("journey_run", RUN | {"agent_role": "lead"}))
    assert seen[-1] == (False, {"code": "internal", "message": "KeyError"})
    seen.append(gate.call("case_get", {"agent_role": "lead"}))

    text = json.dumps(seen) + everything_but_the_scenario(admin) + caplog.text
    assert "B999" not in text and "worker" not in text


def test_the_command_sets_the_scenario_without_saying_it(store, admin, monkeypatch, capsys):
    monkeypatch.setenv("ROOTPROOF_DATABASE_URL", app_url(DB))
    monkeypatch.setenv("ROOTPROOF_TENANT", "acme")

    assert cli.main(["scenario", "set", "--flag", "B999", "--flag", "B998"]) == 0
    store.create_case("cli", "one")
    assert cli.main(["scenario", "clear"]) == 0
    store.create_case("cli", "two")
    assert cli.main(["scenario", "set", "--flag", "oops"]) == 2
    assert cli.main(["scenario", "set", "--flag", "B999", "--stop", "oops"]) == 2
    assert cli.main(["scenario", "set"]) == 2
    store.create_case("cli", "three")
    assert cli.main(["scenario", "set", "--stop", "worker"]) == 0
    printed = capsys.readouterr()
    assert printed.out == "scenario set\nscenario cleared\nscenario set\n"
    store.create_case("cli", "four")

    assert not any(word in printed.err for word in ("B999", "B998", "oops"))
    copied = "SELECT scenario ->> 'flags' FROM cases ORDER BY created_at"
    assert column(admin, copied) == ['["B998", "B999"]', "[]", "[]", "[]"]
    copied = "SELECT scenario ->> 'stopped' FROM cases ORDER BY created_at"
    assert column(admin, copied) == ["[]", "[]", "[]", '["worker"]']


# The browser step budget


def test_each_run_takes_a_browser_step(store, admin):
    shop = Shop()
    gate = session(store, shop, browser_steps=1)
    call(gate, "journey_run", **RUN)
    before = used(admin, gate.case_id)

    assert refused(gate, "journey_run", **RUN) == "budget_exhausted"
    assert used(admin, gate.case_id) == before and len(shop.environment.resets) == 1
    assert status(admin, gate.case_id) == "investigating"  # the rest of the budget is still there
    assert call(gate, "case_get")["budget_left"]["browser_steps"] == 0


@pytest.mark.parametrize("processes", ["one-session", "two-sessions"])
def test_two_runs_cannot_both_take_the_last_browser_step(store, admin, processes):
    shop = Shop()
    first = session(store, shop, browser_steps=1)
    second = first
    if processes == "two-sessions":
        second = session(store, shop, first.case_id, browser_steps=1)
    results = []

    def attempt(gate):
        results.append(gate.call("journey_run", RUN | {"agent_role": "lead"}))

    with slow_checks(store, 0.3):
        threads = [threading.Thread(target=attempt, args=(g,)) for g in (first, second)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert sorted(ok for ok, _ in results) == [False, True]
    assert [r["code"] for ok, r in results if not ok] == ["budget_exhausted"]
    assert len(shop.environment.resets) == 1


def test_waiting_for_another_runs_turn_is_not_the_cases_time(store, admin):
    shop = Shop()
    real = shop.environment.run

    def waits(wait_s=180):
        time.sleep(0.5)
        return real(wait_s)

    shop.environment.run = waits
    gate = session(store, shop)
    call(gate, "journey_run", **RUN)

    waited = column(admin, "SELECT (budget ->> 'waited_s')::float FROM cases")[0]
    assert 0.5 <= waited < 5


# The kill switch


def test_stopping_a_case_ends_its_run_and_records_nothing(store, admin):
    shop = Shop()
    gate = session(store, shop)
    went_on = []

    def stopped_midway(page, values, progress):
        store.stop(gate.case_id)
        progress.step("pay")
        went_on.append(True)

    shop.steps = stopped_midway

    assert refused(gate, "journey_run", **RUN) == "stopped"
    assert went_on == [] and evidence(admin) == [] and findings(admin) == {}
    assert events(admin, gate.case_id)[-1][4] == "stopped"

    shop.steps = passes  # and the environment is free for the next run
    assert call(session(store, shop), "journey_run", **RUN)["result"] == "pass"


def test_a_stop_after_the_last_step_still_records_nothing(store, admin):
    shop = Shop()
    gate = session(store, shop)
    shop.environment.check = lambda: store.stop(gate.case_id)

    assert refused(gate, "journey_run", **RUN) == "stopped"
    assert evidence(admin) == [] and findings(admin) == {}
    assert column(admin, "SELECT count(*) FROM saved_tests") == [0]


@pytest.mark.parametrize("name", ["hypothesis_record", "hypothesis_withdraw"])
def test_a_case_stopped_mid_call_takes_no_hypothesis_change(store, admin, name):
    gate = session(store, Shop())
    one = call(gate, "hypothesis_record", statement="the answer is lost")["hypothesis_id"]
    real = store.locked
    calls = []

    def stop_before_writing(case_id):
        calls.append(case_id)
        if len(calls) == 2:  # the first is the gate's own check
            store.stop(case_id)
        return real(case_id)

    store.locked = stop_before_writing
    given = {"hypothesis_record": {"statement": "x"}}.get(
        name, {"hypothesis_id": one, "reason": "y"}
    )

    assert refused(gate, name, **given) == "stopped"
    assert column(admin, "SELECT status FROM hypotheses") == ["open"]


# Progress


def test_a_long_run_says_how_far_it_has_got(store):
    gate = session(store, Shop())
    said = []

    async def note(progress, total, message):
        said.append((progress, message))

    async def run():
        async with Client(build(gate)) as client:
            arguments = RUN | {"agent_role": "lead"}
            await client.call_tool("journey_run", arguments, progress_callback=note)

    asyncio.run(run())

    assert said == [(1, "place the order")]


# The right status is the journey's to say


@pytest.mark.parametrize(
    ("payment", "wrong"),
    [
        ("succeed", "payment_failed"),
        ("succeed", "cancelled"),
        ("decline", "confirmed"),
        ("error", "confirmed"),
        ("timeout", "confirmed"),
        ("timeout", "pending"),
    ],
)
@pytest.mark.parametrize("name", ["checkout", "order_history"])
def test_a_failure_cannot_be_made_up_by_expecting_the_wrong_status(
    store, admin, name, payment, wrong
):
    shop = Shop()
    gate = Gate(store, MASK, Limits(), testbed=Bed(JOURNEYS, shop.environment, shop.browser))
    call(gate, "case_create", text="It broke")
    call(gate, "case_set_hypothesis", **HYPOTHESIS)
    other = "confirmed" if wrong != "confirmed" else "payment_failed"
    assertion = {"check": "order_status", "expect": wrong, "fails_when": other}
    before = used(admin, gate.case_id)

    code = refused(
        gate, "journey_run", journey=name, params={"payment": payment}, assertion=assertion
    )

    assert code == "invalid" and used(admin, gate.case_id) == before
    assert column(admin, "SELECT budget #>> '{used,browser_steps}' FROM cases") == ["0"]
    assert shop.environment.resets == []


def test_the_list_says_the_right_status_for_each_payment_outcome(store):
    shop = Shop()
    gate = Gate(store, MASK, Limits(), testbed=Bed(JOURNEYS, shop.environment, shop.browser))
    call(gate, "case_create", text="It broke")

    journeys = {j["name"]: j for j in call(gate, "journey_list")["journeys"]}

    for name in ("checkout", "order_history"):
        [status_check] = [c for c in journeys[name]["checks"] if c["check"] == "order_status"]
        assert status_check["expect_for_payment"] == {
            "succeed": "confirmed",
            "decline": "payment_failed",
            "error": "payment_failed",
            "timeout": "payment_failed",
        }
