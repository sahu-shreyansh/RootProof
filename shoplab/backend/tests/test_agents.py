"""Four agents, one case: whichever calls, the server answers the same, and the budget is one."""

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_mcp import (  # noqa: F401  (the fixtures)
    BINDING,
    HYPOTHESIS,
    OTHERS,
    a_challenge,
    a_hypothesis,
    a_request,
    admin,
    allow,
    arguments_for,
    ask,
    bound,
    call,
    column,
    database,
    events,
    gate,
    server,
    slow_checks,
    something_to_verify,
    store,
    used,
)

from rootproof.core.cases.tools import ROLES, TOOLS

# ruff: noqa: F811  (a test asks for an imported fixture by its name)


@pytest.fixture(autouse=True)
def clean_state():
    """These tests don't use the shop."""


def answers(store, admin, name: str, role: str, situation: str) -> tuple:
    """What a fresh case's tool says to ``role``, without what differs between any two cases."""
    limits = {"tool_calls": 1} if situation == "spent" else {}
    session = bound(store, **limits)
    case_id = session.case_id
    evidence = store.add_evidence(case_id, "log", summary="one line")
    a_request(store, case_id)
    suspected = a_hypothesis(store, case_id)
    test_id = something_to_verify(store, case_id, suspected)
    challenged = a_challenge(store, case_id, suspected)
    arguments = arguments_for(name, case_id, evidence, suspected, test_id, challenged)
    allow(admin, name, case_id)
    if situation == "spent":
        call(session, "case_get")
    elif situation == "stopped":
        store.stop(case_id)
    elif situation == "unbound":
        session = gate(store)
    elif situation == "another's":
        arguments = {
            key: "ev_other" if key in TOOLS[name].owns and isinstance(value, str) else value
            for key, value in arguments.items()
        }

    ok, result = session.call(name, arguments | {"agent_role": role})

    text = json.dumps(result, sort_keys=True)
    text = re.sub(r"\b(case|ev|hyp|chal|test|rep|run)_[0-9a-f]{8,}\b", r"\1_ID", text)
    text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(\+00:00|Z)?", "TIME", text)
    text = re.sub(r'"(minutes|duration_ms|elapsed_s|waited_s)": [\d.]+', r'"\1": N', text)
    status = column(admin, "SELECT workflow_status FROM cases WHERE id = %s", case_id)[0]
    return ok, text, status, used(admin, case_id)


@pytest.mark.parametrize("situation", ["allowed", "another's", "spent", "stopped", "unbound"])
@pytest.mark.parametrize("name", OTHERS)
def test_a_tool_answers_the_same_under_every_role(store, admin, name, situation):
    # A case each, so they can't meet. Only one verification runs at a time, whoever asks.
    with ThreadPoolExecutor(1 if name == "cause_verify" else len(ROLES)) as pool:
        told = pool.map(lambda role: answers(store, admin, name, role, situation), ROLES)
        given = dict(zip(ROLES, told, strict=True))

    assert len(set(given.values())) == 1, given
    if situation == "allowed" and name not in ("cause_verify", "case_finish"):
        assert given["lead"][0]  # those two are let in, and then find something missing
    if situation in ("stopped", "unbound"):
        assert not given["lead"][0]


@pytest.mark.parametrize("name", BINDING)
def test_every_role_binds_a_session_alike(store, name):
    made = store.create_case("cli", "It broke")
    for role in ROLES:
        session = gate(store)
        ok, result = session.call(name, arguments_for(name, made, "") | {"agent_role": role})
        assert ok, result


def test_four_agents_together_cannot_pass_the_cases_budget(store, admin):
    session = bound(store, tool_calls=10)
    call(session, "case_set_hypothesis", **HYPOTHESIS)
    agents = [role for role in ROLES if role != "single"]
    results: dict[str, list] = {role: [] for role in agents}

    def work(role):
        for _ in range(6):
            results[role].append(session.call("journey_list", {"agent_role": role}))

    with slow_checks(store, 0.01):
        threads = [threading.Thread(target=work, args=(role,)) for role in agents]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    every = [result for role in agents for result in results[role]]
    assert len(every) == 24 and sum(ok for ok, _ in every) == 9  # one went on the reading
    assert {r["code"] for ok, r in every if not ok} == {"budget_exhausted"}
    assert used(admin, session.case_id) == 10
    # Nobody has a share of their own: a fifth role gets no more either.
    ok, refusal = session.call("journey_list", {"agent_role": "single"})
    assert (ok, refusal["code"]) == (False, "budget_exhausted")
    assert {event[1] for event in events(admin, session.case_id)} == set(ROLES)


# What the agents run on


def kept(admin) -> list:
    return admin.execute(
        "SELECT skill_version, agent_host, model FROM cases ORDER BY created_at"
    ).fetchall()


def test_two_skill_versions_can_be_told_apart(store, admin):
    for version in ("0.1.0", "0.2.0"):
        session = gate(store)
        session.agent_host = "claude-code/2.1.358"
        call(session, "case_create", text="It broke", skill_version=version, model="a-model")
        call(session, "case_set_hypothesis", **HYPOTHESIS)
        call(
            session, "case_finish",
            summary="Nothing failed", steps=["Buy"], suggested_fix="none", missing="a time",
        )  # fmt: skip

    host = "claude-code/2.1.358"
    assert kept(admin) == [("0.1.0", host, "a-model"), ("0.2.0", host, "a-model")]
    reports = column(admin, "SELECT content -> 'agents' FROM reports ORDER BY created_at")
    assert [r["skill_version"] for r in reports] == ["0.1.0", "0.2.0"]
    assert {(r["agent_host"], r["model"], r["took_part"]) for r in reports} == {
        (host, "a-model", "single")
    }


def test_opening_again_keeps_what_was_said_and_a_finished_case_never_changes(store, admin):
    session = gate(store)
    call(session, "case_create", text="It broke", skill_version="0.1.0", model="a-model")
    call(session, "case_open", case_id=session.case_id)
    assert kept(admin) == [("0.1.0", None, "a-model")]

    admin.execute("UPDATE cases SET outcome = 'insufficient_evidence'")
    call(gate(store), "case_open", case_id=session.case_id, skill_version="9.9.9", model="other")
    assert kept(admin) == [("0.1.0", None, "a-model")]


@pytest.mark.parametrize("version", ["one", "0.1", "0.1.0; DROP", 1])
def test_a_skill_version_that_is_not_one_is_refused(store, admin, version):
    ok, result = gate(store).call(
        "case_create", {"text": "It broke", "skill_version": version, "agent_role": "lead"}
    )
    assert (ok, result["code"]) == (False, "invalid")
    assert kept(admin) == []


def test_the_host_is_read_from_the_connection(store, admin):
    import asyncio

    from mcp import Client

    async def session():
        async with Client(server()) as client:
            ok, made = await ask(client, "case_create", text="It broke")
            assert ok, made

    asyncio.run(session())
    ((_, host, _),) = kept(admin)
    assert re.fullmatch(r"\S.*/\S+", host)
