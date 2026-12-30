"""Count paths and answers separately for explicitly selected single-trial T03 model jobs."""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from .check_t03_codex import check_job as check_codex
from .check_t03_http import read_lines, single_trial
from .check_t03_openrouter import check_job as check_openrouter
from .classify_path import classify_path, path_counts


def reviewed_path(job, trial_id):
    """Use only this trial's normalized observations, never a saved score or combined flag."""
    path = job / "reviewed-events.jsonl"
    if not path.exists():
        return None, "pending"
    trial, = read_lines(path)
    if trial["trial_id"] != trial_id or trial["prompt"] != "P0":
        raise ValueError("path review belongs to a different trial or prompt")
    value = classify_path(trial)["ideal_path"]
    return value, "known" if value is not None else "unknown"


def read_trial(job):
    _, _, result = single_trial(job)
    info = result["agent_info"]
    check = check_codex if info["name"] == "codex" else check_openrouter
    report = check(job)
    error = report.get("infrastructure_error")
    ideal, status = None, "excluded"
    if not error:
        try:
            ideal, status = reviewed_path(job, report["trial_id"])
        except (KeyError, OSError, TypeError, ValueError) as exc:
            # A damaged annotation cannot invalidate a verified answer.
            print(f"{job}: invalid path review ({exc})", file=sys.stderr)
            status = "invalid_review"
    return {
        "job_id": report["job_id"], "trial_id": report["trial_id"],
        "model": report["model"], "provider": info["model_info"]["provider"],
        "harness": info["name"], "version": info["version"],
        "infrastructure_error": error, "correct": report["correct"],
        "ideal_path": ideal, "path_status": status,
    }


def summarize(rows):
    valid = [row for row in rows if not row["infrastructure_error"]]
    paths = path_counts(row["ideal_path"] for row in valid)
    correct = sum(row["correct"] for row in valid)
    return {
        "valid": len(valid), "excluded": len(rows) - len(valid),
        "paths": paths,
        "answers": {"correct": correct, "incorrect": len(valid) - correct,
                    "accuracy": correct / len(valid) if valid else None},
    }


def summarize_jobs(jobs):
    trials = []
    groups = defaultdict(list)
    seen = set()
    for job in jobs:
        row = read_trial(job)
        if row["trial_id"] in seen:
            raise ValueError(f"duplicate trial: {row['trial_id']}")
        seen.add(row["trial_id"])
        trials.append(row)
        key = (row["model"], row["harness"], row["version"], row["provider"])
        groups[key].append(row)
    return {
        "total": summarize(trials),
        "groups": [
            {"model": model, "harness": harness, "version": version, "provider": provider, **summarize(rows)}
            for (model, harness, version, provider), rows in groups.items()
        ],
        "trials": trials,
    }


def percent(value):
    return "—" if value is None else f"{value:.1%}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jobs", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true", help="include per-trial IDs, verdicts and review status")
    args = parser.parse_args()
    try:
        report = summarize_jobs(args.jobs)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"T03 summary failed: {exc}\n")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    for group in [*report["groups"], report["total"]]:
        title = (f"{group['model']} · {group['harness']} {group['version']} · {group['provider']}"
                 if "model" in group else "合计")
        paths, answers = group["paths"], group["answers"]
        print(f"{title}  有效 {group['valid']}  排除 {group['excluded']}")
        print(f"  路径  理想 {paths['ideal']}  非理想 {paths['non_ideal']}  未知 {paths['unknown']}"
              f"  已判定中理想占比 {percent(paths['ideal_path_rate'])}  可判定率 {percent(paths['path_coverage'])}")
        print(f"  答案  答对 {answers['correct']}  答错 {answers['incorrect']}  正确率 {percent(answers['accuracy'])}")


if __name__ == "__main__":
    main()
