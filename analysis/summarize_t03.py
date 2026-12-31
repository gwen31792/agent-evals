"""Count paths and answers separately for explicitly selected production jobs."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

from experiments import reference
from experiments.questions import task_code, task_name
from .check_t03_codex import check_job as check_codex
from .evidence import read_lines, single_trial, timestamp
from .check_t03_job import read_json
from .check_t03_openrouter import check_job as check_openrouter
from .classify_path import classify_path, path_counts
from .observe_t03 import infer_path, measure_process


def reviewed_path(job, trial_id, trial, grading=None, code="t03"):
    """Use only this trial's normalized observations, never a saved score or combined flag."""
    path = job / "reviewed-events.jsonl"
    if not path.exists():
        inferred = infer_path(trial, grading) if trial else None
        return inferred, "auto" if inferred and inferred["path_known"] else "pending"
    trial, = read_lines(path)
    if (trial["trial_id"] != trial_id or trial["prompt"] != "P0"
            or trial.get("task", task_name("t03")) != task_name(code)):
        raise ValueError("path review belongs to a different trial or prompt")
    value = classify_path(trial)
    if trial.get("complete") is True:
        source = value["data_source"]
        kind = "html_parse" if source in ("html_parse", "browser_dom") else "review"
        process = measure_process(trial["events"], source_kind=kind)
        if process:
            process = {k: process[k] for k in ("components", "ideal", "match")}
            process.update(source_evidence="review", final_source=source)
        value["process"] = process
    return value, "known" if value["path_known"] else "unknown"


def seconds(period):
    if not period or not period.get("started_at") or not period.get("finished_at"):
        return None
    elapsed = (timestamp(period["finished_at"]) - timestamp(period["started_at"])).total_seconds()
    return round(elapsed, 3) if elapsed >= 0 else None


def measurements(trial, result, report):
    receipt = trial / "preflight.json" if trial else None
    setup = read_json(receipt) if receipt and receipt.is_file() else {}
    usage = result.get("agent_result") or {}
    return {
        "setup_seconds": setup.get("setup_seconds"), "probe_seconds": setup.get("probe_seconds"),
        "agent_seconds": report.get("agent_seconds", seconds(result.get("agent_execution"))),
        "verifier_seconds": seconds(result.get("verifier")), "trial_seconds": seconds(result),
        "input_tokens": report.get("input_tokens", usage.get("n_input_tokens")),
        "cached_tokens": report.get("cached_tokens", usage.get("n_cache_tokens")),
        "output_tokens": report.get("output_tokens", usage.get("n_output_tokens")),
        "estimated_usd": report.get("estimated_usd", usage.get("cost_usd")),
    }


def read_trial(job):
    _, trial, result = single_trial(job)
    info = result["agent_info"]
    check = check_codex if info["name"] == "codex" else check_openrouter
    report = check(job)
    error = report.get("infrastructure_error")
    code = task_code(result.get("task_name", task_name("t03")))
    path, status = None, "excluded"
    if not error:
        try:
            task = result.get("config", {}).get("task", {}).get("path", "")
            grading = reference.load(job, task) if trial else None
            path, status = reviewed_path(job, report["trial_id"], trial, grading, code)
        except (AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
            # A damaged annotation cannot invalidate a verified answer.
            print(f"{job}: invalid path evidence", file=sys.stderr)
            status = "invalid_review"
    path = path or {}
    return {
        "task": task_name(code), "reference_sha256": report.get("reference_sha256"),
        "job_id": report["job_id"], "trial_id": report["trial_id"],
        "model": report["model"], "provider": info["model_info"]["provider"],
        "harness": info["name"], "version": info["version"],
        "infrastructure_error": error, "correct": report["correct"],
        "ideal_path": path.get("ideal_path"), "path_status": status,
        "process": path.get("process"),
        "path_match": path.get("path_match"), "path_components": path.get("path_components"),
        "first_discovery": path.get("first_discovery"), "data_source": path.get("data_source"),
        "diagnosis": report.get("diagnosis"), "task_digest": report.get("task_digest"),
        **measurements(trial, result, report),
    }


def process_summary(rows):
    known = [row["process"] for row in rows if row.get("process") is not None]
    counts = path_counts((row.get("process") or {}).get("ideal") for row in rows)
    successes = {key: sum(p["components"][key] for p in known)
                 for key in ("site_first", "docs_before_query", "json_before_write")}
    return {**counts, "component_counts": successes,
            "targeted": sum(p.get("targeted_step") is not None for p in known),
            "post_verified": sum(bool(p.get("post_check")) for p in known),
            "inferred": sum(bool(p.get("inferred_rows") or p.get("source_inferred")) for p in known),
            "sources": dict(Counter(p.get("final_source", "unknown") for p in known)),
            "score_bounds": [sum(successes.values()) / (3 * len(rows)),
                             (sum(successes.values()) + 3 * counts["unknown"]) / (3 * len(rows))] if rows else None,
            "mean_path_match": sum(successes.values()) / (3 * len(known)) if known else None}


def summarize(rows):
    valid = [row for row in rows if not row["infrastructure_error"]]
    paths = path_counts(row["ideal_path"] for row in valid)
    matches = [row["path_match"] for row in valid
               if row["ideal_path"] is not None and row.get("path_match") is not None]
    paths["mean_path_match"] = fmean(matches) if matches else None
    paths["match_count"] = len(matches)
    correct = sum(row["correct"] for row in valid)
    return {
        "valid": len(valid), "excluded": len(rows) - len(valid),
        "process": process_summary(valid), "paths": paths,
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
    if len({(r["task"], r.get("reference_sha256")) for r in trials}) > 1:
        raise ValueError("summarize each question and reference separately")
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
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="include per-trial IDs, verdicts and review status")
    output.add_argument("--markdown", action="store_true", help="print a standalone offline Markdown report")
    args = parser.parse_args()
    try:
        report = summarize_jobs(args.jobs)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"production summary failed: {exc}\n")
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    if args.markdown:
        from .report_t03 import selected_markdown
        print(selected_markdown(report["trials"]))
        return
    for group in [*report["groups"], report["total"]]:
        title = (f"{group['model']} · {group['harness']} {group['version']} · {group['provider']}"
                 if "model" in group else "合计")
        process, paths, answers = group["process"], group["paths"], group["answers"]
        print(f"{title}  有效 {group['valid']}  排除 {group['excluded']}")
        print(f"  流程  平均吻合度 {percent(process['mean_path_match'])}"
              f"  三项全中率 {percent(process['ideal_path_rate'])}  可判定率 {percent(process['path_coverage'])}")
        print(f"  严格来源  理想 {paths['ideal']}  非理想 {paths['non_ideal']}  未知 {paths['unknown']}"
              f"  已判定中理想占比 {percent(paths['ideal_path_rate'])}  可判定率 {percent(paths['path_coverage'])}"
              f"  平均吻合度 {percent(paths['mean_path_match'])}")
        print(f"  答案  答对 {answers['correct']}  答错 {answers['incorrect']}  正确率 {percent(answers['accuracy'])}")


if __name__ == "__main__":
    main()
