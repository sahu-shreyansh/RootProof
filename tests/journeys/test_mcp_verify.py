"""`cause_verify` on the running stack, for every planted bug. Run by `make journeys`.

Each run resets the shop, so everything in its data is lost.
"""

# ruff: noqa: F811  (a test asks for an imported fixture by its name)

import asyncio
from pathlib import Path

import httpx
import pytest
import yaml
from mcp import Client
from test_mcp_reproduce import (  # noqa: F401  (the fixtures)
    ask,
    database,
    investigate,
    server,
    store,
)

from rootproof.connectors.shoplab_environment import URL as CONTROL_URL

BUGS = Path(__file__).parents[2] / "shoplab/bugs"


def record(bug: str) -> dict:
    return yaml.safe_load((BUGS / f"{bug}.yaml").read_text())


def flags_on() -> set[str]:
    return {f["id"] for f in httpx.get(f"{CONTROL_URL}/flags").json() if f["enabled"]}


async def verify(store, scenario: list[str], bug: str, suspect: dict) -> tuple[dict, dict, dict]:
    """Reproduce ``bug`` with ``scenario`` on, then verify ``suspect`` as its cause."""
    store.set_scenario(scenario, [])
    case_id = store.create_case("cli", "It broke")
    store.set_scenario([], [])
    known = record(bug)
    assertion = known["assertion"]
    if "within_s" in assertion:  # the shop gives up on a payment well before 60 s
        assertion = assertion | {"within_s": 30}
    seen: list[str] = []
    async with Client(server()) as client:
        await investigate(client, case_id, seen)
        run = await ask(
            client,
            "journey_run",
            seen,
            journey=known["trigger"]["journey"],
            params=known["trigger"]["params"],
            assertion=assertion,
        )
        cause = await ask(
            client,
            "hypothesis_record",
            seen,
            statement="this function is at fault",
            suspect=suspect,
            alternatives=[{"statement": "the data is at fault", "note": "it is the seed data"}],
            evidence_ids=run["evidence_ids"],
        )
        answer = await ask(
            client,
            "cause_verify",
            seen,
            hypothesis_id=cause["hypothesis_id"],
            test_id=run["test_id"],
        )
        case = await ask(client, "case_get", seen)
        if answer.get("run_ids"):
            results = []
            for run_id in answer["run_ids"]:
                kept = await ask(client, "evidence_get", seen, evidence_id=run_id)
                results.append(kept["untrusted"]["content"]["result"])
            answer["results"] = results
    assert not [text for text in seen if any(f"B00{n}" in text for n in range(1, 6))]
    return run, answer, case


@pytest.mark.parametrize("bug", ["B001", "B002", "B003", "B004", "B005"])
def test_each_planted_cause_is_verified(store, bug):
    cause = record(bug)["root_cause"]
    suspect = {"file": cause["file"], "function": cause["function"]}

    run, answer, case = asyncio.run(verify(store, [bug], bug, suspect))

    assert run["result"] == "fail", run
    assert (answer["result"], answer["results"]) == ("verified", ["fail", "pass", "fail"]), answer
    assert case["findings"]["staging"]["cause"] == "verified"
    assert flags_on() == {bug}  # as the scenario has it, not as the second run left it


def test_a_wrong_suspect_is_ruled_out_without_switching_anything_on(store):
    other = record("B003")["root_cause"]
    suspect = {"file": other["file"], "function": other["function"]}

    run, answer, case = asyncio.run(verify(store, ["B004"], "B004", suspect))

    assert run["result"] == "fail", run
    assert (answer["result"], answer["results"]) == ("ruled_out", ["fail", "fail"]), answer
    assert case["findings"]["staging"]["cause"] == "none"
    assert flags_on() == {"B004"}


def test_with_the_flag_off_there_is_nothing_to_verify(store):
    cause = record("B001")["root_cause"]
    suspect = {"file": cause["file"], "function": cause["function"]}

    run, answer, case = asyncio.run(verify(store, [], "B001", suspect))

    assert run["result"] == "pass", run
    assert answer["code"] == "invalid", answer
    assert case["budget_left"]["verify_attempts"] == 3
    assert flags_on() == set()
