"""Verify the deterministic HTTP control, independently of model path scoring."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from experiments.pilot.archive import Archive, OPTIONS, TOPLIST, digest
from .check_t03_job import TASK, check_trial, read_json
from .run_t03 import FIXTURES


def check_http(requests, receipts):
    archive = Archive((FIXTURES / "toplist.json").read_bytes())
    query = {"list_date": archive.date, "period_type": "day"}
    expected = [
        ("/healthz", {}), ("/", {}), ("/llms.txt", {}), (OPTIONS, query),
        (TOPLIST, query | {"tag": "l:chinese", "limit": "10"}),
    ]
    if len(requests) != len(expected) or len(receipts) != len(expected) - 1:
        raise ValueError("incomplete or extra control traffic")
    instance = requests[0]["instance"]
    if not re.fullmatch("[0-9a-f]{32}", instance):
        raise ValueError("invalid archive instance")
    seen = set()
    previous = None
    for i, (event, (path, params)) in enumerate(zip(requests, expected, strict=True)):
        start = datetime.fromisoformat(event["started_at"])
        if start.tzinfo is None or (previous and start < previous):
            raise ValueError("invalid request timeline")
        previous = start
        request_id = event["request_id"]
        if not re.fullmatch("[0-9a-f]{32}", request_id) or request_id in seen:
            raise ValueError("invalid or repeated request ID")
        seen.add(request_id)
        status, media, body, _ = archive.render(path, params)
        if (
            event["snapshot_sha256"] != archive.sha256 or event["instance"] != instance
            or event["method"] != "GET" or event["path"] != path or event["params"] != params
            or event["status"] != status or event["media_type"] != media
            or event["bytes"] != len(body) or event["response_sha256"] != digest(body)
        ):
            raise ValueError(f"unexpected archive response for {path}")
        # The preflight is outside the client run and never counts as an agent action.
        if i and receipts[i - 1] != {"request_id": request_id, "response_sha256": digest(body)}:
            raise ValueError(f"client receipt mismatch for {path}")
    return {"instance": instance, "snapshot_sha256": archive.sha256, "client_requests": len(receipts)}


def read_lines(path):
    if path.is_symlink():
        raise ValueError(f"unexpected log symlink: {path}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def check_job(job):
    """Check an actual single-Oracle Harbor job, not a standalone Docker run."""
    summary = read_json(job / "result.json")
    results = list(job.glob("*/result.json"))
    if (
        not summary["id"] or not summary["finished_at"] or summary["n_total_trials"] != 1
        or summary["stats"]["n_completed_trials"] != 1 or summary["stats"]["n_errored_trials"] != 0
        or len(results) != 1
    ):
        raise ValueError("expected a finished single-trial job")
    trial = results[0].parent
    result = read_json(results[0])
    if (
        not result["id"] or result["config"]["job_id"] != summary["id"]
        or result["task_name"] != TASK.name or result["trial_name"] != trial.name
        or result["agent_info"]["name"] != "oracle"
    ):
        raise ValueError("unexpected trial")
    check_trial(trial, result, "oracle")
    manifest = read_json(trial / "artifacts/manifest.json")
    log = trial / "artifacts/archive/requests.jsonl"
    entries = [entry for entry in manifest if entry["destination"] == "artifacts/archive/requests.jsonl"]
    if (
        len(entries) != 1 or entries[0]["service"] != "archive"
        or entries[0]["source"] != "/tmp/requests.jsonl" or entries[0]["type"] != "file"
        or entries[0]["status"] != "ok"
    ):
        raise ValueError("missing or invalid archive log manifest")
    evidence = check_http(read_lines(log), read_lines(trial / "agent/oracle.txt"))
    return {"job_id": summary["id"], "trial_id": result["id"], "correct": 1, **evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check_job(args.job)))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Harbor HTTP control failed: {exc}\n")
