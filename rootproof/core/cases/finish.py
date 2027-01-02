"""Challenges to a cause, and `case_finish`. No AI.

A case that names a cause is finished only once that cause has been challenged and every
challenge answered. The server works out the outcome; the agent only adds its own words.
"""

from collections.abc import Mapping
from typing import Any

from rootproof.connectors.case_store import LockedCase
from rootproof.core.cases.base import (
    ERROR_CODES,
    CaseContext,
    Refused,
    Tool,
    check_open,
    filled,
    text,
)
from rootproof.core.cases.findings import refresh, work_out

_CHALLENGEABLE = ("open", "supported", "verified")
# From the strongest. Production can only ever be likely, so staging wins a tie.
_ENVIRONMENTS = ("staging", "production")
_LABELS = ("insufficient_evidence", "symptom_reproduced", "likely_cause", "cause_verified")


def _strength(finding: Mapping[str, Any]) -> int:
    if finding.get("cause") == "verified":
        return 3
    if finding.get("cause") == "likely":
        return 2
    return 1 if finding.get("reproduction") == "reproduced" else 0


def outcome_of(findings: Mapping[str, Any]) -> tuple[str, str | None]:
    """The strongest finding in any environment, and that environment. With too little
    evidence it is the environment tests ran in, if any."""
    found = [environment for environment in _ENVIRONMENTS if environment in findings]
    if not found:
        return _LABELS[0], None
    best = max(found, key=lambda environment: _strength(findings[environment]))
    return _LABELS[_strength(findings[best])], best


def _named(findings: Mapping[str, Any]) -> set[str]:
    return {
        f["hypothesis_id"] for f in findings.values() if f.get("cause") in ("likely", "verified")
    }


def lacking(findings: Mapping[str, Any], challenges: list[Mapping[str, Any]]) -> list[str]:
    """What still stands between the findings' named causes and finishing the case."""
    named = _named(findings)
    if not named:
        return []
    challenged = {c["hypothesis_id"] for c in challenges if c["counts"]}
    missing = [
        f"{one} has not been challenged as it now reads" for one in sorted(named - challenged)
    ]
    return missing + [
        f"{c.get('challenge_id', 'a challenge')} has no answer"
        for c in challenges
        if not c["answered"]
    ]


def _without_causes(findings: Mapping[str, Any]) -> dict[str, Any]:
    return {
        environment: {k: v for k, v in found.items() if k != "hypothesis_id"} | {"cause": "none"}
        for environment, found in findings.items()
    }


def _settle(case: LockedCase, spent: bool) -> tuple[dict[str, Any], set[str]]:
    """The findings the case would end with, and the causes a spent budget leaves unsettled.

    Raises ``challenge_required`` while there is budget to challenge and answer with.
    """
    findings, _ = work_out(case.facts(), case.hypotheses())
    if missing := lacking(findings, case.challenges()):
        if not spent:
            raise Refused("challenge_required", "; ".join(missing))
        return _without_causes(findings), _named(findings)
    return findings, set()


def _needs_missing(findings: Mapping[str, Any], args: Mapping[str, Any]) -> None:
    if outcome_of(findings)[0] == "insufficient_evidence" and "missing" not in args:
        raise Refused("invalid", "with insufficient evidence, say what is missing")


def _may_finish(case: LockedCase, args: Mapping[str, Any]) -> Refused | None:
    try:
        findings, _ = _settle(case, case.spent)
        _needs_missing(findings, args)
    except Refused as refused:
        return refused
    return None


def _finish(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    with case.store.locked(case.case_id) as locked:
        check_open(locked.status)
        if locked.status not in ("investigating", "reporting"):
            raise Refused("wrong_state", f"case_finish is not allowed while {locked.status}")
        refresh(locked)
        # Only a spent budget moves a case to reporting.
        findings, unsettled = _settle(locked, locked.status == "reporting")
        _needs_missing(findings, args)
        outcome, environment = outcome_of(findings)
        went_through = locked.roles(refused_with=ERROR_CODES)
        report = _report(
            locked, args, findings, unsettled, outcome, environment, went_through, case.role
        )
        locked.set_findings(findings)
        report_id = locked.finish(outcome, environment, report)
    return {"report_id": report_id, "outcome": outcome, "environment": environment}, report_id


def _report(
    case: LockedCase,
    args: Mapping[str, Any],
    findings: Mapping[str, Any],
    unsettled: set[str],
    outcome: str,
    environment: str | None,
    case_roles: list[str],
    role: str,
) -> dict[str, Any]:
    named = _named(findings)
    causes: dict[str, list] = {
        "named": [],
        "not_settled": [],
        "ruled_out": [],
        "withdrawn": [],
        "other": [],
    }
    for one in case.hypotheses():
        if one["id"] in named:
            group = "named"
        elif one["id"] in unsettled:
            group = "not_settled"
        else:
            group = one["status"] if one["status"] in ("ruled_out", "withdrawn") else "other"
        causes[group].append(
            {
                "hypothesis_id": one["id"],
                "status": one["status"],
                "suspect": one["suspect"],
                "evidence_ids": one["evidence_ids"],
                "agent_words": {
                    "statement": one["statement"],
                    "reason": one["withdrawn_reason"],
                },
            }
        )
    challenges = [
        {k: v for k, v in c.items() if k not in ("objections", "answer")}
        | {"agent_words": {"objections": c["objections"], "answer": c["answer"]}}
        for c in case.challenges()
    ]
    # Only calls that went through, this one included.
    roles = sorted(set(case_roles) | {role})
    # A lead that falls back to doing every job is still one agent.
    several = bool(set(roles) - {"lead", "single"})
    return {
        "outcome": outcome,
        "environment": environment,
        "app_version": findings.get(environment, {}).get("app_version"),
        "findings": findings,
        "evidence": case.evidence_links(),
        **{f"{group}_causes": held for group, held in causes.items()},
        "challenges": challenges,
        "agents": {
            "took_part": "several" if several else "single",
            "roles_reported": roles,
            **case.agent(),
        },
        "agent_words": {k: args.get(k) for k in ("summary", "steps", "suggested_fix", "missing")},
    }


def _challengeable(case: LockedCase, args: Mapping[str, Any]) -> Refused | None:
    status = next(h for h in case.hypotheses() if h["id"] == args["hypothesis_id"])["status"]
    if status not in _CHALLENGEABLE:
        return Refused("invalid", f"a {status} hypothesis can't be challenged")
    return None


def _unanswered(case: LockedCase, args: Mapping[str, Any]) -> Refused | None:
    wanted = args["challenge_id"]
    if next(c for c in case.challenges() if c["challenge_id"] == wanted)["answered"]:
        return Refused("invalid", "the challenge has its answer, and an answer is final")
    return None


def _record(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    with case.store.locked(case.case_id) as locked:
        check_open(locked.status)
        if refused := _challengeable(locked, args):
            raise refused
        challenge_id = locked.add_challenge(
            args["hypothesis_id"], args["objections"], args.get("evidence_ids", []), case.role
        )
    return {"challenge_id": challenge_id}, challenge_id


def _answer(case: CaseContext, args: Mapping[str, Any]) -> tuple[dict, str | None]:
    challenge_id = args["challenge_id"]
    with case.store.locked(case.case_id) as locked:
        check_open(locked.status)
        if refused := _unanswered(locked, args):
            raise refused
        locked.answer_challenge(challenge_id, args["answer"], args.get("evidence_ids", []))
        now = next(c for c in locked.challenges() if c["challenge_id"] == challenge_id)
    words = ("objections", "answer")
    shown = {k: v for k, v in now.items() if k not in words}
    return shown | {"untrusted": {k: now[k] for k in words}}, challenge_id


_EVIDENCE = {"type": "array", "maxItems": 50, "items": text("Evidence on this case", 100)}
_STATES = frozenset({"investigating"})

TOOLS = (
    Tool(
        "challenge_record",
        "Say what the evidence for a cause does not show, or what else would explain it. "
        "Record one even if you find no objection, saying what you checked.",
        _record,
        inputs={
            "hypothesis_id": text("The cause being challenged", 100),
            "objections": filled("What is wrong or not proven", 8000),
            "evidence_ids": _EVIDENCE,
        },
        required=("hypothesis_id", "objections"),
        states=_STATES,
        owns={"hypothesis_id": "hypothesis", "evidence_ids": "evidence"},
        precheck=_challengeable,
    ),
    Tool(
        "challenge_answer",
        "Answer a challenge. An answer is final.",
        _answer,
        inputs={
            "challenge_id": text("The challenge", 100),
            "answer": filled("The answer", 8000),
            "evidence_ids": _EVIDENCE,
        },
        required=("challenge_id", "answer"),
        states=_STATES,
        owns={"challenge_id": "challenge", "evidence_ids": "evidence"},
        precheck=_unanswered,
    ),
    Tool(
        "case_finish",
        "Finish the case with a report. The server sets the outcome. A cause needs a "
        "challenge, and every challenge an answer, first.",
        _finish,
        inputs={
            "summary": filled("What happened, in your words", 8000),
            "steps": {"type": "array", "maxItems": 50, "items": filled("One step to reproduce it")},
            "suggested_fix": filled("A change, or where to look", 8000),
            "missing": filled("What would be needed to get further", 8000),
        },
        required=("summary", "steps", "suggested_fix"),
        states=frozenset({"investigating", "reporting"}),
        after_budget=True,
        precheck=_may_finish,
    ),
)
