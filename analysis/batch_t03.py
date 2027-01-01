"""Offline reconstruction of one explicit batch. Never glob unrelated Jobs."""

import argparse
import json
import re
from pathlib import Path

from experiments.native import ROOT
from experiments import questions, reference
from experiments.reference import digest
from .check_t03_job import check_artifacts, read_grade, read_json
from .observe_t03 import VERSION
from .report_t03 import IDENTITY, compare_versions, save_json, write_report
from .summarize_t03 import measurements, read_trial

JOBS = ROOT / "jobs"
EVIDENCE_ERRORS = (AttributeError, KeyError, OSError, TypeError, ValueError, IndexError)
OBSERVATION_FILES = (
    "score_v7.py",
    "summarize_t03.py",
    "report_t03.py",
    "trace_requests.py",
    "observe_t03.py",
    "classify_path.py",
    "trace_source.py",
    "trace_pages.py",
    "trace_flow.py",
    "trace_shell.py",
    "trace_conditions.py",
    "trace_commands.py",
    "trace_lineage.py",
    "trace_delivery.py",
)


def inputs(task="t03"):
    files = [
        questions.PROMPTS / questions.task_name(task) / "instruction.md",
        *(questions.TEMPLATE / p for p in ("task.toml", "tests/evaluate.py", "tests/test.sh", "environment/Dockerfile")),
        *(ROOT / "experiments" / p for p in ("native.py", "questions.py", "reference.py")),
        *(ROOT / "analysis" / p for p in OBSERVATION_FILES),
    ]
    return {p.name: digest(p.read_bytes()) for p in files}


def manifest_inputs(manifest):
    return inputs(questions.task_code(manifest["task"]))


def slot_config(manifest, slot):
    config = manifest["agents"][slot["agent"]]
    pin = manifest["reference"]
    return config | {"task_path": reference.task_path(pin), "reference": pin}


def schedule(manifest):
    names = set(manifest["agents"])
    rounds = manifest["order"]
    task = questions.task_code(manifest["task"])
    if (not names or not rounds or len(rounds) != manifest["rounds"]
            or manifest["schema"] != 2 or manifest["origin"] != questions.ORIGIN
            or manifest["dates"] != list(questions.dates(task)) or manifest["path_metric"] != VERSION
            or manifest["concurrency"] != 1 or manifest["prompt"] != "P0" or manifest["timeout_sec"] != 300):
        raise ValueError("invalid production batch")
    if manifest["mode"] == "live":
        pin = manifest["reference"]
        if (pin["task"] != task or pin["origin"] != questions.ORIGIN or pin["source"] != manifest["reference_source"]
                or pin["prompt_sha256"] != manifest["inputs"]["instruction.md"]
                or set(pin["counts"]) != set(manifest["dates"])):
            raise ValueError("reference belongs to a different task")
        if "reference_after" in manifest and manifest["status"] == "complete":
            after = manifest["reference_after"]
            if any(after.get(k) != v for k, v in pin.items() if k != "fetched_at"):
                raise ValueError("reference changed during the batch")
    for i, order in enumerate(rounds, 1):
        if len(order) != len(names) or set(order) != names:
            raise ValueError("each agent must occur exactly once per round")
        for j, name in enumerate(order, 1):
            yield {"round": i, "position": j, "agent": name}


def failed_trial(trial, result, config):
    """Keep bad or incomplete evidence out of the denominator. Preserve raw reward separately."""
    info = result.get("exception_info") or {}
    error = info.get("exception_type")
    if error in ("AgentSetupTimeoutError", "EnvironmentStartTimeoutError", "VerifierTimeoutError",
                 "RewardFileNotFoundError", "VerifierError"):
        return "excluded", error
    if error and not result.get("agent_execution"):
        return "excluded", "setup_failed"
    if error == "AgentTimeoutError":
        # Only an actual answer-phase timeout with a verified empty/incorrect
        # submission qualifies. Never turn a lost transfer into a scored zero.
        receipt = read_json(trial / "preflight.json")
        elapsed = measurements(trial, result, {})["agent_seconds"]
        if (receipt["container"] and receipt["container"] == receipt["answer_container"]
                and receipt["name"] == f"{trial.name}__env" and receipt["cli"].endswith(" " + config["version"])
                and receipt["tool"].startswith("PASS:") and elapsed is not None and elapsed >= 300
                and result.get("verifier_environment_mode") == "separate"
                and result.get("reward_valid") is True
                and result["verifier_result"]["rewards"] == {"correct": 0}):
            grading = reference.load(trial.parent, config["task_path"])
            grade = check_artifacts(trial, missing_answer=not (trial / "artifacts/app/answer.json").exists(),
                                    grading=grading)
            if grade == read_grade(trial / "verifier") and grade[0] == {"correct": 0}:
                return "valid", "answer_timeout"
    return "pending", "evidence_unverified"


def audit_attempt(attempt, config):
    name, dirname = attempt["agent"], attempt["job"]
    task_name = Path(config["task_path"]).name
    code = questions.task_code(task_name)
    if not re.fullmatch(code + "-" + re.escape(name) + r"-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", dirname):
        raise ValueError("unexpected job directory")
    job = JOBS / dirname
    if job.is_symlink() or job.parent != JOBS:
        raise ValueError("invalid job location")
    row = {k: attempt[k] for k in ("round", "position", "agent", "job")}
    row["task"] = task_name
    row.update({k: config[k] for k in IDENTITY})
    row["reference_sha256"] = config["reference"]["sha256"]
    row.update(status="pending", reason="evidence_unverified", correct=None, ideal_path=None, path_match=None,
               path_status="pending", path_score=None, infrastructure_error=None, usage_delta_usd=attempt.get("usage_delta_usd"),
               elapsed_seconds=attempt.get("elapsed_seconds"))
    if attempt.get("blocked"):
        return row | {"reason": "launcher_blocked"}
    try:
        summary = read_json(job / "result.json")
        result_path, = job.glob("*/result.json")
        trial = result_path.parent
        result = read_json(result_path)
        saved = result["config"]
        if (not result["id"] or not summary["id"] or saved["job_id"] != summary["id"]
                or saved["trial_name"] != trial.name or result["trial_name"] != trial.name
                or result["task_name"] != task_name or saved["task"]["path"] != config["task_path"]
                or saved["agent"]["model_name"] != f"{config['provider']}/{config['model']}"
                or saved["agent"]["kwargs"]["version"] != config["version"]
                or saved["agent"]["import_path"] != config["adapter"]
                or summary["n_total_trials"] != 1 or summary["stats"]["n_retries"] != 0):
            return row | {"reason": "scope_mismatch"}
        raw = ((result.get("verifier_result") or {}).get("rewards") or {}).get("correct")
        row.update(job_id=summary["id"], trial_id=result["id"],
                   correct=raw if type(raw) is int and raw in (0, 1) else None)
        row.update(measurements(trial, result, {}))
        if result.get("exception_info"):
            status, reason = failed_trial(trial, result, config)
            return row | {"status": status, "reason": reason}
        verified = read_trial(job)
        if (any(verified[k] != config[k] for k in IDENTITY)
                or any(row[k] != verified[k] for k in ("job_id", "trial_id", "correct"))):
            return row | {"reason": "scope_mismatch"}
        error = verified["infrastructure_error"]
        return row | verified | {"status": "excluded" if error else "valid", "reason": error}
    except EVIDENCE_ERRORS:
        return row


def replay(manifest):
    if manifest["schema"] != 2 or manifest["inputs"] != manifest_inputs(manifest):
        raise ValueError("different batch schema, task or scoring inputs")
    if manifest["mode"] != "live":
        raise ValueError("plans and simulations cannot enter the live leaderboard")
    planned = list(schedule(manifest))
    attempts = manifest["attempts"]
    if len(attempts) > len(planned) or (manifest["status"] == "complete" and len(attempts) != len(planned)):
        raise ValueError("unexpected attempt count")
    rows, seen = [], set()
    for attempt, slot in zip(attempts, planned):
        if any(attempt[k] != v for k, v in slot.items()) or attempt["job"] in seen:
            raise ValueError("duplicate or out-of-order attempt")
        seen.add(attempt["job"])
        row = audit_attempt(attempt, slot_config(manifest, slot))
        for field in ("job_id", "trial_id", "task_digest"):
            if attempt.get(field) and row.get(field) != attempt[field]:
                raise ValueError(f"saved {field} does not match batch")
        rows.append(row)
    return rows


def reassess(directory, output):
    """Change only the observation rules. Require the same jobs, scores and non-path inputs."""
    path = directory / "manifest.json"
    original = read_json(path)
    current = manifest_inputs(original)
    def fixed(values):
        return {k: v for k, v in values.items() if k not in OBSERVATION_FILES}

    if (original["status"] != "complete" or fixed(original["inputs"]) != fixed(current)
            or not original["inputs"].get("observe_t03.py")):
        raise ValueError("reassessment requires a complete batch with unchanged task and grading inputs")
    manifest = original | {
        "inputs": current, "path_metric": VERSION,
        "original_inputs": original["inputs"],
        "original_manifest_sha256": digest(path.read_bytes()),
    }
    rows = replay(manifest)
    old = [json.loads(line) for line in (directory / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
    for prior, row in zip(old, rows, strict=True):
        for key in ("round", "position", "agent", "job", "job_id", "trial_id", "status", "correct",
                    "task_digest", "estimated_usd", "usage_delta_usd", *IDENTITY):
            if prior.get(key) != row.get(key):
                raise ValueError(f"reassessment changed {key}")
    previous = read_json(directory / "summary.json")
    output.mkdir(parents=True, exist_ok=False)
    save_json(output / "manifest.json", manifest)
    summary = write_report(output, manifest, rows)
    compare_versions(output, previous, summary, old, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="batch directory containing manifest.json")
    parser.add_argument("--reassess-paths", type=Path, metavar="NEW_DIRECTORY",
                        help="rescore saved paths offline, preserving original reports and all non-path inputs")
    args = parser.parse_args()
    try:
        if args.reassess_paths:
            reassess(args.directory, args.reassess_paths)
            print(args.reassess_paths / "report.md")
            return
        manifest = read_json(args.directory / "manifest.json")
        rows = replay(manifest)
        write_report(args.directory, manifest, rows)
    except EVIDENCE_ERRORS as exc:
        parser.exit(1, f"Cannot rebuild production report: {exc}\n")
    print(args.directory / "report.md")


if __name__ == "__main__":
    main()
