"""What a case's test runs and hypotheses add up to. Only the server works this out."""

from typing import Any

from rootproof.connectors.case_store import LockedCase


def work_out(
    evidence: list[dict[str, Any]], hypotheses: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, str]]:
    """The findings for each environment, and the status of each hypothesis still in play.

    ``evidence`` and ``hypotheses`` are in the order they were made or last reworded.
    """
    runs = [e for e in evidence if e["type"] == "test_run" and e["result"] in ("pass", "fail")]

    findings: dict[str, Any] = {}
    for run in runs:
        found = findings.setdefault(
            run["environment"], {"reproduction": "not_reproduced", "cause": "none"}
        )
        if run["result"] == "fail":
            found["reproduction"] = "reproduced"
        if run["result"] == "fail" or found["reproduction"] != "reproduced":
            found["test_id"], found["app_version"] = run["test_id"], run["app_version"]

    # What can make a cause likely: a failed run, its telemetry, or the reporter's own request.
    qualifying = {run["id"]: run for run in runs if run["result"] == "fail"}
    qualifying |= {e["id"]: e for e in evidence if e.get("qualifies")}

    statuses = {}
    for hypothesis in hypotheses:
        if hypothesis["status"] not in ("open", "supported"):
            continue
        behind = [qualifying[i] for i in hypothesis["evidence_ids"] if i in qualifying]
        supported = bool(hypothesis["alternatives"] and behind)
        statuses[hypothesis["id"]] = "supported" if supported else "open"
        if supported:
            for one in behind:
                found = findings.setdefault(
                    one["environment"],
                    {"reproduction": "not_tried", "app_version": one["app_version"]},
                )
                found.update(cause="likely", hypothesis_id=hypothesis["id"])

    # What cause_verify saw stands, whatever happens to the other hypotheses.
    for hypothesis in hypotheses:
        if hypothesis["status"] != "verified":
            continue
        seen = hypothesis["verification"]
        found = findings.setdefault(seen["environment"], {"reproduction": "reproduced"})
        found.update(
            cause="verified",
            hypothesis_id=hypothesis["id"],
            test_id=seen["test_id"],
            app_version=seen["app_version"],
        )
    return findings, statuses


def refresh(case: LockedCase) -> None:
    """Work the findings out again, after a run or a change to a hypothesis."""
    hypotheses = case.hypotheses()
    findings, statuses = work_out(case.facts(), hypotheses)
    for hypothesis in hypotheses:
        status = statuses.get(hypothesis["id"], hypothesis["status"])
        if status != hypothesis["status"]:
            case.change_hypothesis(hypothesis["id"], {"status": status})
    case.set_findings(findings)
