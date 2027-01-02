"""`cause_verify` against a real PostgreSQL and a shop that is pretended."""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import json
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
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
    status,
    store,
    used,
)
from test_reproduce import Shop, everything_but_the_scenario, evidence, findings
from test_runner import FakeEnvironment

from rootproof.connectors.browser import SeenRequest
from rootproof.connectors.shoplab_switches import ShopLabSwitches
from rootproof.connectors.test_environment import (
    EnvironmentFailure,
    RunLockBusy,
    Scenario,
)
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits
from rootproof.core.cases.verify import decide
from rootproof.core.reproduce.assertions import Verdict
from rootproof.core.reproduce.runner import JourneyFailed

ROOT = Path(__file__).parents[3]
RUN = {"journey": "checkout", "params": {"payment": "timeout"}, "assertion": ASSERTION}
SUSPECT = {"file": "shop/orders.py", "function": "place"}
CALLER = {"file": "shop/orders.py", "function": "checkout"}
OTHER = [{"statement": "the queue is slow", "note": "nothing is queued"}]
ON = Scenario(frozenset({"B001"}))
OFF = Scenario()


class Switches:
    """One switch, B001, for one function."""

    def without(self, suspect, scenario):
        if dict(suspect) != SUSPECT:
            return None
        return Scenario(scenario.flags - {"B001"}, scenario.stopped)


class Scripted(Shop):
    """A shop whose runs end as ``script`` says, one letter for each: f, p or e."""

    def __init__(self):
        super().__init__(self.run)
        self.script: list[str] = []
        self.during = lambda number: None
        self.made = 0
        self.finished = 0  # runs that reached their end

    def run(self, page, values, progress):
        self.made += 1
        self.total = getattr(self, "total", 0) + 1
        self.browser.requests[:] = [
            SeenRequest(f"r{self.total}a", "GET", "/api/cart", 200),
            SeenRequest(f"r{self.total}b", "POST", "/api/orders", 201),
        ]
        progress.step("place the order")
        progress.order_request_id = f"r{self.total}b"
        outcome = self.script.pop(0) if self.script else "f"
        self.during(self.made)
        progress.step("wait")  # a stopped case's run ends here
        self.finished += 1
        if outcome == "e":
            raise JourneyFailed("the page did not load")
        progress.conclude(Verdict(outcome == "p", "the order stayed pending"))

    def bed(self, **settings):
        return self.testbed(switches=Switches(), **settings)


class Case:
    """A case with a failed test and a hypothesis, ready to be verified."""

    def __init__(self, store, shop=None, scenario=("B001",), suspect=SUSPECT, **limits):
        store.set_scenario(list(scenario), [])
        self.store, self.shop, self.limits = store, shop or Scripted(), limits
        self.gate = self.session()
        call(self.gate, "case_create", text="My order stays pending")
        call(self.gate, "case_set_hypothesis", **HYPOTHESIS)
        self.case_id = self.gate.case_id
        run = call(self.gate, "journey_run", **RUN)
        self.test_id, self.run_id = run["test_id"], run["run_id"]
        self.hypothesis_id = self.record(suspect=suspect)
        self.shop.made = 0
        self.shop.environment.scenarios.clear()

    def session(self) -> Gate:
        return Gate(self.store, MASK, Limits(**self.limits), testbed=self.shop.bed())

    def record(self, **fields) -> str:
        given = {
            "statement": "the answer is lost",
            "suspect": SUSPECT,
            "alternatives": OTHER,
            "evidence_ids": [self.run_id],
        } | fields
        given = {k: v for k, v in given.items() if v is not None}
        return call(self.gate, "hypothesis_record", **given)["hypothesis_id"]

    def args(self, **changes) -> dict:
        return {"hypothesis_id": self.hypothesis_id, "test_id": self.test_id} | changes

    def verify(self, script="", **changes) -> dict:
        self.shop.script = list(script)
        return call(self.gate, "cause_verify", **self.args(**changes))


def attempts(admin, case_id) -> int:
    query = "SELECT (budget #>> '{used,verify_attempts}')::int FROM cases WHERE id = %s"
    return column(admin, query, case_id)[0]


def hypothesis_status(admin, hypothesis_id) -> str:
    return column(admin, "SELECT status FROM hypotheses WHERE id = %s", hypothesis_id)[0]


# The table


@pytest.mark.parametrize(
    ("was_on", "script", "result", "runs"),
    [
        (True, "fpf", "verified", 3),
        (True, "fff", "ruled_out", 3),
        (True, "pfp", "ruled_out", 3),
        (True, "ffp", "ruled_out", 3),
        (True, "ppp", "could_not_test", 3),
        (True, "fpp", "could_not_test", 3),
        (True, "ppf", "could_not_test", 3),
        (True, "e", "could_not_test", 1),
        (True, "fe", "could_not_test", 2),
        (True, "ffe", "could_not_test", 3),
        (True, "fpe", "could_not_test", 3),
        (False, "ff", "ruled_out", 2),
        (False, "fp", "ruled_out", 2),
        (False, "pp", "could_not_test", 2),
        (False, "pf", "could_not_test", 2),
        (False, "e", "could_not_test", 1),
        (False, "fe", "could_not_test", 2),
    ],
)
def test_the_runs_decide_as_the_designs_table_says(store, admin, was_on, script, result, runs):
    case = Case(store, scenario=("B001",) if was_on else ("B002",))

    answer = case.verify(script)

    assert answer["result"] == result and len(answer["run_ids"]) == runs
    new_status = {"verified": "verified", "ruled_out": "ruled_out"}.get(result, "supported")
    assert hypothesis_status(admin, case.hypothesis_id) == new_status
    cause = {"verified": "verified", "ruled_out": "none"}.get(result, "likely")
    assert findings(admin)["staging"]["cause"] == cause
    assert status(admin, case.case_id) == "investigating"


@pytest.mark.parametrize(
    ("was_on", "results", "expected"),
    [
        (True, ["fail", "pass", "fail"], "verified"),
        (True, ["fail", "pass"], "could_not_test"),
        (False, ["fail"], "could_not_test"),
        (True, [], "could_not_test"),
    ],
)
def test_a_run_that_is_missing_concludes_nothing(was_on, results, expected):
    assert decide(was_on, results) == expected


# The switch


def test_the_cause_is_off_for_the_second_run_only(store):
    case = Case(store)

    case.verify("fpf")

    assert case.shop.environment.scenarios == [ON, OFF, ON]


def test_a_cause_the_scenario_does_not_have_on_is_never_switched_on(store):
    case = Case(store, scenario=("B002",))

    case.verify("ff")

    assert case.shop.environment.scenarios == [Scenario(frozenset({"B002"}))] * 2


@pytest.mark.parametrize(
    "given",
    [{"suspect": CALLER}, {"suspect": {"service": "worker"}}, {"method": "candidate_fix"}],
    ids=["a-caller", "a-service", "candidate-fix"],
)
def test_where_nothing_can_be_switched_nothing_runs(store, admin, given):
    case = Case(store, suspect=given.get("suspect", SUSPECT))

    changes = {k: v for k, v in given.items() if k == "method"}
    answer = case.verify("fpf", **changes)

    assert answer == {
        "result": "could_not_test",
        "run_ids": [],
        "evidence_ids": [],
        "attempts_left": 2,
    }
    assert case.shop.made == 0 and case.shop.environment.scenarios == []
    assert hypothesis_status(admin, case.hypothesis_id) == "supported"
    assert status(admin, case.case_id) == "investigating"


def test_no_answer_event_or_evidence_names_a_switch(store, admin):
    case = Case(store)

    text = json.dumps(case.verify("fpf")) + everything_but_the_scenario(admin)

    for hidden in ("B001", "flag", "switch", "scenario"):
        assert hidden not in text, hidden


# The scenario is put back


def test_an_error_with_the_cause_off_still_puts_the_scenario_back(store):
    case = Case(store)

    case.verify("fe")

    assert case.shop.environment.scenarios == [ON, OFF, ON]


def test_a_stop_with_the_cause_off_still_puts_the_scenario_back(store, admin):
    case = Case(store)
    case.shop.during = lambda number: number == 2 and store.stop(case.case_id)
    case.shop.script = list("fpf")
    case.shop.finished = 0

    ok, result = case.gate.call("cause_verify", {"agent_role": "lead"} | case.args())

    assert (ok, result["code"]) == (False, "stopped")
    assert "nothing was recorded" not in result["message"]  # the first run is kept
    assert "nothing more" in result["message"]
    assert case.shop.finished == 1  # the second run was cut short, and there was no third
    assert case.shop.environment.scenarios == [ON, OFF, ON]
    assert status(admin, case.case_id) == "stopped"
    assert hypothesis_status(admin, case.hypothesis_id) == "supported"
    runs = column(admin, "SELECT run_id FROM request_traces WHERE run_id = 'discarded'")
    assert runs  # the stopped run's requests are still a test run's


def test_a_failure_of_rootproof_itself_still_puts_the_scenario_back(store, admin, monkeypatch):
    case = Case(store)
    real, calls = store.add_waited, []

    def add_waited(case_id, seconds):
        calls.append(seconds)
        if len(calls) == 3:  # after the run with the cause off
            raise RuntimeError("the database went away")
        real(case_id, seconds)

    monkeypatch.setattr(store, "add_waited", add_waited)

    assert refused(case.gate, "cause_verify", **case.args()) == "internal"
    assert case.shop.environment.scenarios == [ON, OFF, ON]
    assert status(admin, case.case_id) == "investigating"
    assert attempts(admin, case.case_id) == 1


class Unusable(FakeEnvironment):
    def __init__(self, error):
        super().__init__()
        self.error = error

    @contextmanager
    def run(self, wait_s=180):
        raise self.error
        yield


@pytest.mark.parametrize(
    "error", [RunLockBusy("another run"), EnvironmentFailure("B001 refused")], ids=["busy", "down"]
)
def test_without_the_environment_no_attempt_is_used(store, admin, error):
    case = Case(store)
    case.shop.environment = Unusable(error)
    case.gate = case.session()
    call(case.gate, "case_open", case_id=case.case_id)

    ok, result = case.gate.call("cause_verify", {"agent_role": "lead"} | case.args())

    assert (ok, result["code"]) == (False, "unavailable") and "B001" not in result["message"]
    assert attempts(admin, case.case_id) == 0
    assert status(admin, case.case_id) == "investigating"


# Attempts


def invalid_cases(store, case) -> dict:
    withdrawn = case.record()
    call(case.gate, "hypothesis_withdraw", hypothesis_id=withdrawn, reason="not it")
    ruled_out = case.record()
    store_status = "UPDATE hypotheses SET status = 'ruled_out' WHERE id = %s"
    case.shop.script = ["p"]
    passed = call(
        case.gate,
        "journey_run",
        **(
            RUN
            | {"params": {"payment": "succeed"}}
            | {
                "assertion": {
                    "check": "order_status",
                    "expect": "confirmed",
                    "fails_when": "pending",
                }
            }
        ),
    )
    return {
        "withdrawn": {"hypothesis_id": withdrawn},
        "ruled_out": {"hypothesis_id": ruled_out, "_sql": store_status},
        "no_suspect": {"hypothesis_id": case.record(suspect=None)},
        "no_evidence": {"hypothesis_id": case.record(evidence_ids=None)},
        "test_passed": {"test_id": passed["test_id"]},
    }


@pytest.mark.parametrize(
    "why", ["withdrawn", "ruled_out", "no_suspect", "no_evidence", "test_passed"]
)
def test_a_call_refused_as_invalid_uses_nothing(store, admin, why):
    case = Case(store)
    changes = invalid_cases(store, case)[why]
    if sql := changes.pop("_sql", None):
        admin.execute(sql, (changes["hypothesis_id"],))
    before = used(admin, case.case_id)
    case.shop.made = 0

    assert refused(case.gate, "cause_verify", **case.args(**changes)) == "invalid"

    assert attempts(admin, case.case_id) == 0 and used(admin, case.case_id) == before
    assert case.shop.made == 0


@pytest.mark.parametrize("field", ["hypothesis_id", "test_id"])
def test_another_cases_hypothesis_or_test_is_not_found(store, admin, field):
    other = Case(store)
    case = Case(store)

    theirs = {field: getattr(other, field)}

    assert refused(case.gate, "cause_verify", **case.args(**theirs)) == "not_found"
    assert attempts(admin, case.case_id) == 0


def test_there_are_three_attempts(store, admin):
    case = Case(store)

    left = [case.verify("ppp")["attempts_left"] for _ in range(3)]

    assert left == [2, 1, 0]
    assert refused(case.gate, "cause_verify", **case.args()) == "budget_exhausted"
    assert attempts(admin, case.case_id) == 3


def test_overlapping_calls_run_one_verification_at_a_time(store, admin):
    case = Case(store)
    running, go_on = threading.Event(), threading.Event()
    case.shop.during = lambda number: (running.set(), go_on.wait(30))
    other = Case(store, shop=case.shop)
    case.shop.during = lambda number: (running.set(), go_on.wait(30))
    case.shop.script, answers = list("fpf"), []
    first = threading.Thread(
        target=lambda: answers.append(call(case.gate, "cause_verify", **case.args()))
    )
    first.start()
    assert running.wait(30)
    second = case.session()
    call(second, "case_open", case_id=case.case_id)

    same = refused(second, "cause_verify", **case.args())
    another = refused(other.gate, "cause_verify", **other.args())
    go_on.set()
    first.join()

    assert (same, another) == ("wrong_state", "invalid")
    assert answers[0]["result"] == "verified"
    assert (attempts(admin, case.case_id), attempts(admin, other.case_id)) == (1, 0)


def test_many_calls_at_once_never_pass_three_attempts(store, admin):
    case = Case(store)
    case.shop.during = lambda number: time.sleep(0.05)
    sessions = [case.session() for _ in range(8)]
    for one in sessions:
        call(one, "case_open", case_id=case.case_id)

    def ask(one):
        for _ in range(3):
            one.call("cause_verify", {"agent_role": "lead"} | case.args())

    threads = [threading.Thread(target=ask, args=(one,)) for one in sessions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert 1 <= attempts(admin, case.case_id) <= 3


# While it runs


def test_while_verifying_only_reading_the_case_works(store, admin):
    case = Case(store)
    other = case.session()
    call(other, "case_open", case_id=case.case_id)
    answers = {}

    def during(number):
        if number != 1:
            return
        answers["state"] = call(other, "case_get")["workflow_status"]
        call(other, "evidence_list")
        call(other, "evidence_get", evidence_id=case.run_id)
        for name, given in [
            ("journey_run", RUN),
            ("case_set_hypothesis", HYPOTHESIS),
            ("hypothesis_record", {"statement": "another"}),
            ("hypothesis_update", {"hypothesis_id": case.hypothesis_id, "statement": "x"}),
            ("hypothesis_withdraw", {"hypothesis_id": case.hypothesis_id, "reason": "x"}),
            ("cause_verify", case.args()),
        ]:
            answers[name] = refused(other, name, **given)

    case.shop.during = during
    case.verify("fpf")

    assert answers.pop("state") == "verifying"
    assert set(answers.values()) == {"wrong_state"}


def test_a_claim_reworded_while_it_was_tested_is_not_the_one_verified(store, admin):
    case = Case(store)

    def during(number):
        if number == 2:
            with store.locked(case.case_id) as locked:
                locked.change_hypothesis(case.hypothesis_id, {"suspect": CALLER})

    case.shop.during = during

    assert case.verify("fpf")["result"] == "verified"
    assert hypothesis_status(admin, case.hypothesis_id) == "supported"
    assert findings(admin)["staging"]["cause"] == "likely"


def test_if_the_hold_is_lost_nothing_is_concluded(store, admin):
    case = Case(store)

    def during(number):
        if number == 3:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory'"
                " AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
            )

    case.shop.during = during

    assert case.verify("fpf")["result"] == "could_not_test"
    assert hypothesis_status(admin, case.hypothesis_id) == "supported"


# A server that dies


def test_a_case_left_verifying_goes_back_when_opened(store, admin):
    case = Case(store)
    admin.execute("UPDATE cases SET workflow_status = 'verifying'")
    admin.execute("UPDATE cases SET budget = jsonb_set(budget, '{used,verify_attempts}', '1')")

    opened = call(case.session(), "case_open", case_id=case.case_id)

    assert opened["workflow_status"] == "investigating"
    assert opened["budget_left"]["verify_attempts"] == 2
    assert case.shop.environment.scenarios == []  # the next run's reset puts the shop back


def test_a_verification_running_elsewhere_is_left_alone(store, admin):
    case = Case(store)
    admin.execute("UPDATE cases SET workflow_status = 'verifying'")

    with store.verification(case.case_id) as alive:
        assert alive()
        opened = call(case.session(), "case_open", case_id=case.case_id)

    assert opened["workflow_status"] == "verifying"
    assert case.shop.environment.scenarios == []


CHILD = """
import sys, time
sys.path.insert(0, {tests!r})
from test_mcp import MASK, DB, app_url, call
from test_verify import Scripted
from rootproof.connectors.postgres.store import PostgresCaseStore
from rootproof.core.cases.gate import Gate
from rootproof.core.cases.limits import Limits

shop = Scripted()

def during(number):
    if number == 2:  # with the cause off
        print("running", flush=True)
        time.sleep(600)

shop.during = during
shop.script = list("fpf")
store = PostgresCaseStore(app_url(DB), "acme", MASK)
gate = Gate(store, MASK, Limits(), testbed=shop.bed())
call(gate, "case_open", case_id={case_id!r})
call(gate, "cause_verify", **{args!r})
"""


def test_after_the_server_is_killed_the_case_can_be_opened_again(store, admin):
    case = Case(store)
    code = CHILD.format(tests=str(Path(__file__).parent), case_id=case.case_id, args=case.args())
    child = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout.readline().strip() == "running", child.stderr.read()
        early = call(case.session(), "case_open", case_id=case.case_id)
        assert early["workflow_status"] == "verifying"  # it is still alive
    finally:
        child.kill()
        child.wait()

    for _ in range(50):  # the database notices the closed connection
        opened = call(case.session(), "case_open", case_id=case.case_id)
        if opened["workflow_status"] == "investigating":
            break
        time.sleep(0.1)

    assert opened["workflow_status"] == "investigating"
    assert opened["budget_left"]["verify_attempts"] == 2
    assert case.shop.environment.scenarios == []


# Budget, evidence and findings


def test_the_runs_do_not_use_up_the_cases_minutes(store, admin):
    case = Case(store)
    case.shop.during = lambda number: time.sleep(0.3)

    case.verify("fpf")

    waited = column(admin, "SELECT (budget ->> 'waited_s')::float FROM cases")[0]
    assert waited >= 0.9


def test_the_three_runs_are_evidence(store, admin):
    case = Case(store)

    answer = case.verify("fpf")

    kept = {row[0]: row for row in evidence(admin)}
    runs = [kept[run_id] for run_id in answer["run_ids"]]
    assert [row[1] for row in runs] == ["test_run"] * 3
    assert [row[9]["result"] for row in runs] == ["fail", "pass", "fail"]
    assert [row[9]["verification"]["run"] for row in runs] == [1, 2, 3]
    assert {row[9]["test_id"] for row in runs} == {case.test_id}
    saved = column(admin, "SELECT DISTINCT run_id FROM request_traces")
    assert set(answer["run_ids"]) <= set(saved)
    assert events(admin, case.case_id)[-1][4] == ",".join(["verified", *answer["run_ids"]])


def test_a_verified_finding_stays_when_other_causes_change(store, admin):
    case = Case(store)
    case.verify("fpf")
    verified = findings(admin)["staging"]

    other = case.record(suspect=CALLER)
    assert findings(admin)["staging"] == verified
    call(case.gate, "hypothesis_update", hypothesis_id=other, statement="reworded")
    call(case.gate, "hypothesis_withdraw", hypothesis_id=other, reason="not it")
    call(case.gate, "journey_run", **RUN)

    assert findings(admin)["staging"] == verified
    assert (verified["cause"], verified["hypothesis_id"]) == ("verified", case.hypothesis_id)
    assert verified["test_id"] == case.test_id and verified["reproduction"] == "reproduced"


def test_a_verified_hypothesis_ruled_out_by_another_test_is_no_longer_verified(store, admin):
    case = Case(store)
    case.verify("fpf")

    case.verify("fff")

    assert findings(admin)["staging"]["cause"] == "none"


# ShopLab's switches, from the bug records

BUGS = {
    "B001": [("shoplab/backend/shoplab/api/orders.py", "checkout")],
    "B002": [
        ("shoplab/frontend/app/checkout/page.tsx", "CheckoutPage"),
        ("shoplab/frontend/components/checkout-view.tsx", "CheckoutView"),
    ],
    "B003": [("shoplab/backend/shoplab/api/cart.py", "find_coupon")],
    "B004": [("shoplab/backend/shoplab/api/cart.py", "price_cart")],
    "B005": [("shoplab/backend/shoplab/api/orders.py", "_place")],
}
EVERY = Scenario(frozenset(BUGS))


@pytest.mark.parametrize(
    ("bug", "file", "function"),
    [(bug, *target) for bug, targets in BUGS.items() for target in targets],
)
def test_each_bugs_suspect_takes_that_flag_off_and_no_other(bug, file, function):
    switches = ShopLabSwitches(ROOT / "shoplab/bugs")

    off = switches.without({"file": file, "function": function}, EVERY)

    assert off == Scenario(EVERY.flags - {bug})
    assert switches.without({"file": file, "function": function}, OFF) == OFF


@pytest.mark.parametrize(
    "suspect",
    [
        {"file": "shoplab/backend/shoplab/api/orders.py", "function": "Checkout"},
        {"file": "shoplab/backend/shoplab/api/orders.py", "function": "checkout "},
        {"file": "orders.py", "function": "checkout"},
        {"file": "./shoplab/backend/shoplab/api/orders.py", "function": "checkout"},
        {"file": "shoplab/backend/shoplab/api/cart.py", "function": "checkout"},
        {"file": "shoplab/backend/shoplab/api/cart.py", "function": "view_cart"},
        {"service": "payments"},
        {"service": "Worker"},
        {"service": "shoplab-api"},
    ],
)
def test_only_an_exact_target_finds_a_switch(suspect):
    assert ShopLabSwitches(ROOT / "shoplab/bugs").without(suspect, EVERY) is None


@pytest.mark.parametrize("name", ["worker", "shoplab-worker", "orders-worker", "orders worker"])
def test_a_stopped_services_suspect_starts_that_service_and_changes_no_flag(name):
    switches = ShopLabSwitches(ROOT / "shoplab/bugs")
    down = Scenario(EVERY.flags, frozenset({"worker"}))

    assert switches.without({"service": name}, down) == EVERY
    # Running already: the same scenario, so that it is never stopped to see what happens.
    assert switches.without({"service": name}, EVERY) == EVERY


def test_a_flags_suspect_leaves_a_stopped_service_stopped():
    suspect = {"file": "shoplab/backend/shoplab/api/orders.py", "function": "checkout"}
    down = Scenario(frozenset(), frozenset({"worker"}))

    assert ShopLabSwitches(ROOT / "shoplab/bugs").without(suspect, down) == down


class Slow(FakeEnvironment):
    """A shop whose turn is a while coming, so the case is still investigating."""

    def __init__(self):
        super().__init__()
        self.asked, self.give = threading.Event(), threading.Event()

    @contextmanager
    def run(self, wait_s=180):
        self.asked.set()
        self.give.wait(30)
        yield self


def test_calls_refused_because_one_is_running_use_no_tool_call(store, admin):
    case = Case(store)
    case.shop.environment = Slow()
    sessions = [case.session() for _ in range(4)]
    for one in sessions:
        call(one, "case_open", case_id=case.case_id)
    before = used(admin, case.case_id)
    case.shop.script, answers = list("fpf"), []
    first = threading.Thread(
        target=lambda: answers.append(call(sessions[0], "cause_verify", **case.args()))
    )
    first.start()
    assert case.shop.environment.asked.wait(30)

    others = []
    late = [
        threading.Thread(
            target=lambda one=one: others.append(refused(one, "cause_verify", **case.args()))
        )
        for one in sessions[1:]
    ]
    for thread in late:
        thread.start()
    time.sleep(0.5)
    case.shop.environment.give.set()
    for thread in [first, *late]:
        thread.join()

    assert answers[0]["result"] == "verified"
    assert set(others) <= {"invalid", "wrong_state"} and len(others) == 3
    assert used(admin, case.case_id) == before + 1
    assert attempts(admin, case.case_id) == 1
