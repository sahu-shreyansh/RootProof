"""`challenge_record`, `challenge_answer` and `case_finish`, with a shop that is pretended."""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import json
import threading

import psycopg
import pytest
from test_mcp import (  # noqa: F401  (the fixtures)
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
from test_reproduce import evidence, findings
from test_verify import CALLER, RUN, SUSPECT, Case, Scripted

from rootproof.apps import cli
from rootproof.connectors.postgres.store import PostgresCaseStore
from rootproof.core.cases.base import ROLES
from rootproof.core.cases.finish import lacking, outcome_of

REPORT = {
    "summary": "The order stayed pending.",
    "steps": ["Add a product", "Pay, and let the payment time out"],
    "suggested_fix": "Mark the order as failed.",
}
UNSAID = {"skill_version": None, "agent_host": None, "model": None}  # what the agents run on
PASSES = {
    "journey": "checkout",
    "params": {"payment": "succeed"},
    "assertion": {"check": "order_status", "expect": "confirmed", "fails_when": "pending"},
}


def challenge(case, hypothesis_id=None, **given) -> str:
    return call(
        case.gate,
        "challenge_record",
        hypothesis_id=hypothesis_id or case.hypothesis_id,
        objections=given.pop("objections", "nothing shows the answer was lost"),
        **given,
    )["challenge_id"]


def answer(case, challenge_id, words="the log line shows it", **given) -> dict:
    return call(case.gate, "challenge_answer", challenge_id=challenge_id, answer=words, **given)


def settle(case, hypothesis_id=None) -> str:
    challenge_id = challenge(case, hypothesis_id)
    answer(case, challenge_id)
    return challenge_id


def finish(case, **changes) -> dict:
    return call(case.gate, "case_finish", **(REPORT | changes))


def not_finished(case, **changes) -> str:
    return refused(case.gate, "case_finish", **(REPORT | changes))


def spend(admin) -> None:
    """The case has used all its tool calls."""
    admin.execute("UPDATE cases SET budget = jsonb_set(budget, '{limits,tool_calls}', '0')")


def report(admin) -> dict:
    (only,) = column(admin, "SELECT content FROM reports")
    return only


def outcome(admin) -> tuple:
    query = "SELECT outcome, outcome_environment, workflow_status FROM cases"
    return admin.execute(query).fetchone()


def bare(store, *runs) -> Case:
    """A case with the complaint read and these runs made, and no cause."""
    case = Case.__new__(Case)
    case.store, case.shop, case.limits = store, Scripted(), {}
    case.gate = case.session()
    call(case.gate, "case_create", text="Something looked odd")
    call(case.gate, "case_set_hypothesis", **HYPOTHESIS)
    case.case_id = case.gate.case_id
    for script, run in runs:
        case.shop.script = [script]
        call(case.gate, "journey_run", **run)
    return case


# The challenge before a named cause


def test_a_named_cause_needs_a_challenge_and_an_answer(store, admin):
    case = Case(store)
    before = used(admin, case.case_id)

    assert not_finished(case) == "challenge_required"
    assert used(admin, case.case_id) == before
    challenge_id = challenge(case)
    assert not_finished(case) == "challenge_required"
    answer(case, challenge_id)
    done = finish(case)

    assert (done["outcome"], done["environment"]) == ("likely_cause", "staging")
    assert outcome(admin) == ("likely_cause", "staging", "awaiting_review")


def test_a_verified_cause_needs_a_challenge_too(store, admin):
    case = Case(store)
    case.verify("fpf")

    assert not_finished(case) == "challenge_required"
    settle(case)

    assert finish(case)["outcome"] == "cause_verified"


@pytest.mark.parametrize("change", [{"statement": "reworded"}, {"suspect": CALLER}])
def test_an_answered_challenge_does_not_count_once_the_claim_changes(store, admin, change):
    case = Case(store)
    settle(case)
    call(case.gate, "hypothesis_update", hypothesis_id=case.hypothesis_id, **change)

    assert not_finished(case) == "challenge_required"
    settle(case)

    assert finish(case)["outcome"] == "likely_cause"


@pytest.mark.parametrize("change", [{"statement": "reworded"}, {"suspect": CALLER}])
def test_a_challenge_that_no_longer_counts_still_needs_an_answer(store, admin, change):
    case = Case(store)
    old = challenge(case)
    call(case.gate, "hypothesis_update", hypothesis_id=case.hypothesis_id, **change)

    assert not_finished(case) == "challenge_required"
    settle(case)  # a new one counts, but the old one still needs its answer
    assert not_finished(case) == "challenge_required"
    answer(case, old)

    assert finish(case)["outcome"] == "likely_cause"


def test_a_change_that_is_not_to_the_claim_keeps_the_challenge(store, admin):
    case = Case(store)
    settle(case)
    call(
        case.gate,
        "hypothesis_update",
        hypothesis_id=case.hypothesis_id,
        alternatives=[{"statement": "another", "note": "less likely"}],
    )

    assert finish(case)["outcome"] == "likely_cause"


def test_every_challenge_on_the_case_needs_an_answer(store, admin):
    case = Case(store)
    other = case.record(suspect=CALLER)
    settle(case)
    unanswered = challenge(case, other)

    assert not_finished(case) == "challenge_required"
    answer(case, unanswered)
    assert finish(case)["outcome"] == "likely_cause"


def test_with_no_named_cause_nothing_needs_a_challenge(store, admin):
    case = Case(store)
    challenge(case)  # never answered
    call(case.gate, "hypothesis_withdraw", hypothesis_id=case.hypothesis_id, reason="not it")

    assert finish(case)["outcome"] == "symptom_reproduced"


def test_every_hypothesis_the_findings_name_needs_its_own_challenge():
    named = {
        "staging": {"cause": "verified", "hypothesis_id": "hyp_1"},
        "production": {"cause": "likely", "hypothesis_id": "hyp_2"},
    }
    one = {"hypothesis_id": "hyp_1", "counts": True, "answered": True}

    assert lacking(named, [one])
    assert lacking(named, [one, one | {"hypothesis_id": "hyp_2", "counts": False}])
    assert lacking(named, [one, one | {"hypothesis_id": "hyp_2", "answered": False}])
    assert not lacking(named, [one, one | {"hypothesis_id": "hyp_2"}])


# Challenges


@pytest.mark.parametrize("blank", ["", "   ", "\n\t"])
def test_a_blank_objection_or_answer_is_refused(store, admin, blank):
    case = Case(store)

    given = {"hypothesis_id": case.hypothesis_id, "objections": blank}
    assert refused(case.gate, "challenge_record", **given) == "invalid"
    challenge_id = challenge(case)
    given = {"challenge_id": challenge_id, "answer": blank}
    assert refused(case.gate, "challenge_answer", **given) == "invalid"
    assert column(admin, "SELECT answer FROM challenges") == [None]


def test_an_answer_is_final(store, admin):
    case = Case(store)
    challenge_id = settle(case)
    before = used(admin, case.case_id)

    given = {"challenge_id": challenge_id, "answer": "something else"}
    assert refused(case.gate, "challenge_answer", **given) == "invalid"

    assert column(admin, "SELECT answer FROM challenges") == ["the log line shows it"]
    assert used(admin, case.case_id) == before


def test_of_overlapping_answers_one_is_kept(store, admin):
    case = Case(store)
    challenge_id = challenge(case)
    sessions = [case.session() for _ in range(4)]
    for one in sessions:
        call(one, "case_open", case_id=case.case_id)
    results = []

    def ask(number, one):
        given = {"agent_role": "lead", "challenge_id": challenge_id, "answer": f"answer {number}"}
        results.append((number, one.call("challenge_answer", given)[0]))

    threads = [threading.Thread(target=ask, args=pair) for pair in enumerate(sessions)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    (winner,) = [number for number, ok in results if ok]
    assert column(admin, "SELECT answer FROM challenges") == [f"answer {winner}"]


@pytest.mark.parametrize("gone", ["withdrawn", "ruled_out"])
def test_a_cause_that_is_gone_cannot_be_challenged(store, admin, gone):
    case = Case(store)
    challenge(case)  # it can be, while it is in play
    admin.execute("UPDATE hypotheses SET status = %s", (gone,))

    given = {"hypothesis_id": case.hypothesis_id, "objections": "why"}

    assert refused(case.gate, "challenge_record", **given) == "invalid"


def test_a_challenge_changes_no_status_and_no_finding(store, admin):
    case = Case(store)
    query = "SELECT status, claim_changed_at FROM hypotheses"
    before = (admin.execute(query).fetchall(), findings(admin))

    answer(case, challenge(case, evidence_ids=[case.run_id]), evidence_ids=[case.run_id])

    assert (admin.execute(query).fetchall(), findings(admin)) == before


@pytest.mark.parametrize("role", ROLES)
def test_the_rules_are_the_same_for_every_agent(store, admin, role):
    case = Case(store)

    def ask(name, **given):
        return case.gate.call(name, given | {"agent_role": role})

    assert ask("case_finish", **REPORT)[1]["code"] == "challenge_required"
    ok, made = ask("challenge_record", hypothesis_id=case.hypothesis_id, objections="why")
    assert ok, made
    ok, answered = ask("challenge_answer", challenge_id=made["challenge_id"], answer="because")
    assert ok, answered
    ok, done = ask("case_finish", **REPORT)

    assert ok and done["outcome"] == "likely_cause"
    assert column(admin, "SELECT agent_role FROM challenges") == [role]


def test_a_challenge_is_masked_and_shown_as_the_agents_own_text(store, admin):
    case = Case(store)
    challenge_id = challenge(case, objections="ask asha@example.com")
    shown = answer(case, challenge_id, "I asked asha@example.com")

    stored = column(admin, "SELECT objections || answer FROM challenges")[0]
    assert "asha@example.com" not in stored + json.dumps(shown)
    assert set(shown["untrusted"]) == {"objections", "answer"}


# A spent budget


@pytest.mark.parametrize("challenged", [False, True], ids=["never", "unanswered"])
def test_a_spent_budget_ends_without_a_named_cause(store, admin, challenged):
    case = Case(store)
    if challenged:
        challenge(case)
    spend(admin)

    done = finish(case)

    assert (done["outcome"], done["environment"]) == ("symptom_reproduced", "staging")
    assert findings(admin)["staging"]["cause"] == "none"
    assert "hypothesis_id" not in findings(admin)["staging"]
    assert column(admin, "SELECT status FROM hypotheses") == ["supported"]
    written = report(admin)
    (kept,) = written["not_settled_causes"]
    assert kept["hypothesis_id"] == case.hypothesis_id and written["named_causes"] == []
    assert len(written["challenges"]) == int(challenged)


@pytest.mark.parametrize("verified", [False, True])
def test_a_spent_budget_keeps_a_cause_that_was_challenged_and_answered(store, admin, verified):
    case = Case(store)
    if verified:
        case.verify("fpf")
    settle(case)
    spend(admin)

    done = finish(case)

    assert done["outcome"] == ("cause_verified" if verified else "likely_cause")
    assert report(admin)["not_settled_causes"] == []


def test_once_the_budget_is_spent_nothing_can_be_challenged(store, admin):
    case = Case(store)
    challenge_id = challenge(case)
    spend(admin)

    given = {"hypothesis_id": case.hypothesis_id, "objections": "why"}
    assert refused(case.gate, "challenge_record", **given) == "budget_exhausted"
    given = {"challenge_id": challenge_id, "answer": "because"}
    assert refused(case.gate, "challenge_answer", **given) == "budget_exhausted"


# The outcome label


def test_a_failed_run_alone_is_symptom_reproduced(store, admin):
    case = bare(store, ("f", RUN))

    done = finish(case)

    assert (done["outcome"], done["environment"]) == ("symptom_reproduced", "staging")


@pytest.mark.parametrize(
    ("runs", "environment"), [([], None), ([("p", PASSES)], "staging")], ids=["none", "passed"]
)
def test_a_clean_complaint_ends_as_insufficient_evidence(store, admin, runs, environment):
    case = bare(store, *runs)
    before = used(admin, case.case_id)

    assert not_finished(case) == "invalid"  # what is missing has to be said
    assert not_finished(case, missing="  ") == "invalid"
    assert used(admin, case.case_id) == before
    done = finish(case, missing="an order ID and the time it happened")

    assert (done["outcome"], done["environment"]) == ("insufficient_evidence", environment)
    assert outcome(admin) == ("insufficient_evidence", environment, "awaiting_review")
    assert report(admin)["agent_words"]["missing"] == "an order ID and the time it happened"


@pytest.mark.parametrize(
    ("staging", "production", "expected"),
    [
        (("reproduced", "verified"), None, ("cause_verified", "staging")),
        (("reproduced", "none"), ("not_tried", "likely"), ("likely_cause", "production")),
        (("reproduced", "likely"), ("not_tried", "likely"), ("likely_cause", "staging")),
        (("reproduced", "none"), None, ("symptom_reproduced", "staging")),
        (("not_reproduced", "none"), None, ("insufficient_evidence", "staging")),
        (None, None, ("insufficient_evidence", None)),
    ],
)
def test_the_outcome_is_the_strongest_finding(staging, production, expected):
    found = {
        environment: {"reproduction": pair[0], "cause": pair[1]}
        for environment, pair in (("staging", staging), ("production", production))
        if pair
    }

    assert outcome_of(found) == expected


@pytest.mark.parametrize(
    "extra", [{"outcome": "cause_verified"}, {"environment": "production"}, {"findings": {}}]
)
def test_the_agent_cannot_send_the_outcome(store, admin, extra):
    case = Case(store)
    settle(case)

    assert not_finished(case, **extra) == "invalid"
    assert outcome(admin) == (None, None, "investigating")


@pytest.mark.parametrize("field", ["summary", "steps", "suggested_fix"])
def test_a_report_needs_the_agents_words(store, admin, field):
    case = Case(store)
    settle(case)

    assert not_finished(case, **{field: [" "] if field == "steps" else " "}) == "invalid"


# The report


def test_the_report_holds_what_the_design_lists(store, admin):
    case = Case(store)
    withdrawn = case.record(suspect=CALLER)
    call(case.gate, "hypothesis_withdraw", hypothesis_id=withdrawn, reason="no trace of it")
    ruled_out = case.record(suspect=CALLER)
    admin.execute("UPDATE hypotheses SET status = 'ruled_out' WHERE id = %s", (ruled_out,))
    case.verify("fpf")
    challenge_id = settle(case)

    done = finish(case)

    written = report(admin)
    assert done["report_id"] == column(admin, "SELECT id FROM reports")[0]
    assert (written["outcome"], written["environment"]) == ("cause_verified", "staging")
    assert written["app_version"] == "9.9"
    assert written["findings"] == findings(admin)
    assert [e["evidence_id"] for e in written["evidence"]] == [row[0] for row in evidence(admin)]
    assert all(e["type"] and e["summary"] for e in written["evidence"])
    assert [c["hypothesis_id"] for c in written["named_causes"]] == [case.hypothesis_id]
    assert written["named_causes"][0]["suspect"] == SUSPECT
    assert [c["hypothesis_id"] for c in written["ruled_out_causes"]] == [ruled_out]
    (gone,) = written["withdrawn_causes"]
    assert gone["hypothesis_id"] == withdrawn
    assert gone["agent_words"]["reason"] == "no trace of it"
    (asked,) = written["challenges"]
    assert asked["challenge_id"] == challenge_id and asked["answered"] and asked["counts"]
    assert asked["agent_words"] == {
        "objections": "nothing shows the answer was lost",
        "answer": "the log line shows it",
    }
    assert written["agents"] == {"took_part": "single", "roles_reported": ["lead"]} | UNSAID
    assert written["agent_words"] == REPORT | {"missing": None}


@pytest.mark.parametrize(
    ("roles", "took_part"),
    [
        (["skeptic"], "several"),
        (["single"], "single"),
        (["lead"], "single"),
        (["evidence"], "several"),
    ],
)
def test_the_report_says_whether_one_agent_or_several_took_part(store, admin, roles, took_part):
    case = Case(store)
    settle(case)
    for role in roles:
        ok, _ = case.gate.call("case_get", {"agent_role": role})
        assert ok

    finish(case)

    assert (
        report(admin)["agents"]
        == {
            "took_part": took_part,
            "roles_reported": sorted({"lead", *roles}),
        }
        | UNSAID
    )


def test_a_refused_call_does_not_count_as_taking_part(store, admin):
    case = Case(store)
    settle(case)
    given = {"agent_role": "skeptic", "hypothesis_id": case.hypothesis_id, "objections": " "}
    ok, _ = case.gate.call("challenge_record", given)
    assert not ok

    finish(case)

    assert report(admin)["agents"] == {"took_part": "single", "roles_reported": ["lead"]} | UNSAID


def test_the_agents_text_in_a_report_is_masked(store, admin):
    case = Case(store)
    settle(case)

    finish(
        case,
        summary="asha@example.com could not pay",
        steps=["call +91 98765 43210"],
        suggested_fix="write to asha@example.com",
        missing="asha@example.com",
    )

    text = json.dumps(report(admin))
    assert "asha@example.com" not in text and "98765" not in text


def test_the_app_can_neither_change_nor_remove_a_report(store, admin):
    case = Case(store)
    settle(case)
    finish(case)

    with psycopg.connect(app_url(DB), autocommit=True) as conn:
        for query in ("UPDATE reports SET content = '{}'", "DELETE FROM reports"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(query)


def test_case_get_shows_the_outcome_and_its_environment(store, admin):
    case = Case(store)
    settle(case)
    finish(case)

    shown = call(case.gate, "case_get")

    assert (shown["outcome"], shown["outcome_environment"]) == ("likely_cause", "staging")


def test_a_person_can_print_the_report(store, admin, monkeypatch, capsys):
    case = Case(store)
    settle(case)
    finish(case)
    monkeypatch.setenv("ROOTPROOF_DATABASE_URL", app_url(DB))
    monkeypatch.setenv("ROOTPROOF_TENANT", "acme")
    capsys.readouterr()

    assert cli.main(["report", case.case_id]) == 0
    assert json.loads(capsys.readouterr().out) == report(admin)
    assert cli.main(["report", "case_nothing"]) == 1
    theirs = PostgresCaseStore(app_url(DB), "globex", MASK)
    assert theirs.report(case.case_id) is None


# Once, and then no more


def test_a_case_is_finished_once(store, admin):
    case = Case(store)
    settle(case)
    first = finish(case)

    assert not_finished(case) == "wrong_state"
    assert column(admin, "SELECT id FROM reports") == [first["report_id"]]


def test_of_overlapping_finishes_one_succeeds(store, admin):
    case = Case(store)
    settle(case)
    sessions = [case.session() for _ in range(6)]
    for one in sessions:
        call(one, "case_open", case_id=case.case_id)
    results = []

    def ask(one):
        results.append(one.call("case_finish", REPORT | {"agent_role": "lead"}))

    threads = [threading.Thread(target=ask, args=(one,)) for one in sessions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sum(ok for ok, _ in results) == 1
    assert {result["code"] for ok, result in results if not ok} == {"wrong_state"}
    assert len(column(admin, "SELECT id FROM reports")) == 1


def test_a_stopped_case_is_not_finished(store, admin):
    case = Case(store)
    settle(case)
    store.stop(case.case_id)

    assert not_finished(case) == "stopped"
    assert column(admin, "SELECT count(*) FROM reports") == [0]


def test_a_case_being_verified_is_not_finished(store, admin):
    case = Case(store)
    settle(case)
    other = case.session()
    call(other, "case_open", case_id=case.case_id)
    answers = []
    case.shop.during = lambda number: answers.append(refused(other, "case_finish", **REPORT))

    case.verify("fpf")

    assert answers == ["wrong_state"] * 3
    assert column(admin, "SELECT count(*) FROM reports") == [0]


def test_a_finished_case_takes_no_more_changes(store, admin):
    case = Case(store)
    challenge_id = settle(case)
    finish(case)
    before = (evidence(admin), findings(admin), outcome(admin), report(admin))

    for name, given in [
        ("journey_run", RUN),
        ("case_set_hypothesis", HYPOTHESIS),
        ("hypothesis_record", {"statement": "another"}),
        ("hypothesis_update", {"hypothesis_id": case.hypothesis_id, "statement": "x"}),
        ("hypothesis_withdraw", {"hypothesis_id": case.hypothesis_id, "reason": "x"}),
        ("challenge_record", {"hypothesis_id": case.hypothesis_id, "objections": "x"}),
        ("challenge_answer", {"challenge_id": challenge_id, "answer": "x"}),
        ("cause_verify", case.args()),
        ("repo_locate", {"word": "order"}),
        ("release_at", {"time": "2027-01-01T10:00:00+00:00"}),
        ("traces_query", {"request_id": "req_x"}),
        ("logs_query", {"request_id": "req_x"}),
    ]:
        assert refused(case.gate, name, **given) == "wrong_state", name

    assert (evidence(admin), findings(admin), outcome(admin), report(admin)) == before


def test_a_run_still_going_when_the_case_is_finished_is_not_kept(store, admin):
    case = Case(store)
    settle(case)
    other = case.session()
    call(other, "case_open", case_id=case.case_id)
    done = []
    case.shop.during = lambda number: done.append(call(other, "case_finish", **REPORT))
    before = evidence(admin)

    assert refused(case.gate, "journey_run", **RUN) == "wrong_state"

    assert done and evidence(admin) == before
    ran = [event for event in events(admin, case.case_id) if event[2] == "journey_run"]
    assert ran[-1][4] == "wrong_state"
