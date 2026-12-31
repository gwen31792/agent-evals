"""Offline Job identity and native log checks."""

import json
from datetime import datetime
from pathlib import Path

from experiments.questions import task_code
from .check_t03_job import read_json


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("expected a timestamp with a time zone")
    return parsed


def log_lines(path):
    if path.is_symlink():
        raise ValueError(f"unexpected log symlink: {path}")
    return path.read_text(encoding="utf-8").splitlines()


def read_lines(path):
    return [json.loads(line) for line in log_lines(path)]


def single_trial(job):
    summary = read_json(job / "result.json")
    stats = summary["stats"]
    results = list(job.glob("*/result.json"))
    if (
        not summary["id"] or not summary["finished_at"] or summary["n_total_trials"] != 1
        or stats["n_completed_trials"] != 1 or stats["n_errored_trials"] != 0
        or stats["n_retries"] != 0 or len(results) != 1
    ):
        raise ValueError("expected a finished single-trial job")
    trial = results[0].parent
    result = read_json(results[0])
    config = result["config"]
    task_code(result["task_name"])
    if (
        not result["id"] or config["job_id"] != summary["id"]
        or result["task_name"] != Path(config["task"]["path"]).name or result["trial_name"] != trial.name
        or config["trial_name"] != trial.name or config["environment"]["type"] != "docker"
    ):
        raise ValueError("unexpected trial")
    return summary, trial, result
