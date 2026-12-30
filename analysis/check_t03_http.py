"""Verify the deterministic HTTP control, independently of model path scoring."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from experiments.pilot.archive import Archive, OPTIONS, TOPLIST, digest
from .check_t03_job import TASK, check_trial, read_json
from .run_t03 import FIXTURES


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("expected a timestamp with a time zone")
    return parsed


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
        start = timestamp(event["started_at"])
        if previous and start < previous:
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


def check_agent_requests(requests, archive=None):
    """Check the control probe and site, without assuming the Oracle's request order."""
    archive = archive or Archive((FIXTURES / "toplist.json").read_bytes())
    if not requests or (requests[0]["method"], requests[0]["path"], requests[0]["status"]) != (
        "GET", "/healthz", 200,
    ):
        raise ValueError("missing preflight probe")
    instance = requests[0]["instance"]
    ids = set()
    for event in requests:
        rid = event["request_id"]
        if (
            event["instance"] != instance or not re.fullmatch("[0-9a-f]{32}", instance)
            or event["snapshot_sha256"] != archive.sha256
            or not re.fullmatch("[0-9a-f]{32}", rid) or rid in ids
        ):
            raise ValueError("mismatched archive or duplicate request")
        ids.add(rid)
        # The site redacts unrecognized parameters and tag values. Do not
        # reconstruct failed requests or pretend the redacted data was delivered.
        if event["status"] != 200:
            continue
        status, media, body, _ = archive.render(
            event["path"], event["params"], markdown=event["media_type"] == "text/markdown",
        )
        if event["method"] == "HEAD":
            body = b""
        if (event["method"] not in ("GET", "HEAD") or status != 200 or media != event["media_type"]
                or event["bytes"] != len(body) or digest(body) != event["response_sha256"]):
            raise ValueError("archive response cannot be reproduced")
    return instance


def log_lines(path):
    if path.is_symlink():
        raise ValueError(f"unexpected log symlink: {path}")
    return path.read_text(encoding="utf-8").splitlines()


def read_lines(path):
    return [json.loads(line) for line in log_lines(path)]


def check_collection(trial, result, requests):
    # Harbor 0.32 can continue collecting after a failed main-service stop.
    # A successful download alone does not establish the order of operations.
    milestones = [
        "Healthcheck passed",
        "Collect hook in service 'main' completed",
        "Main service stopped",
        "Collecting sidecar artifacts from services: ['archive']",
    ]
    lines = log_lines(trial / "trial.log")
    stop_failed = any(line.startswith("Failed to stop main service before sidecar collection") for line in lines)
    if stop_failed or [line for line in lines if line in milestones] != milestones:
        raise ValueError("missing or out-of-order Harbor collection evidence")

    # A complete request/receipt pair from another run also passes check_http.
    # Only the Trial timestamps include a timezone in Harbor 0.32.
    execution = result["agent_execution"]
    start = timestamp(execution["started_at"])
    finish = timestamp(execution["finished_at"])
    probe, *client = (timestamp(event["started_at"]) for event in requests)
    if not (
        timestamp(result["started_at"]) <= probe < start <= finish <= timestamp(result["finished_at"])
        and all(start <= sent <= finish for sent in client)
    ):
        raise ValueError("archive traffic outside the Harbor trial or agent execution window")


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
    if (
        not result["id"] or config["job_id"] != summary["id"]
        or result["task_name"] != TASK.name or result["trial_name"] != trial.name
        or config["trial_name"] != trial.name or config["environment"]["type"] != "docker"
    ):
        raise ValueError("unexpected trial")
    return summary, trial, result


def archive_log(trial):
    manifest = read_json(trial / "artifacts/manifest.json")
    log = trial / "artifacts/archive/requests.jsonl"
    entries = [entry for entry in manifest if entry["destination"] == "artifacts/archive/requests.jsonl"]
    if (
        len(entries) != 1 or entries[0]["service"] != "archive"
        or entries[0]["source"] != "/tmp/requests.jsonl" or entries[0]["type"] != "file"
        or entries[0]["status"] != "ok"
    ):
        raise ValueError("missing or invalid archive log manifest")
    return read_lines(log)


def check_job(job):
    """Check an actual single-Oracle Harbor job, not a standalone Docker run."""
    summary, trial, result = single_trial(job)
    config = result["config"]
    if (
        config["task"]["path"] != f"private/pilot/{TASK.name}"
        or config["agent"]["name"] != "oracle" or config["agent"]["model_name"] is not None
        or result["agent_info"]["name"] != "oracle" or result["agent_info"]["model_info"] is not None
    ):
        raise ValueError("unexpected trial")
    if summary["stats"]["evals"]["oracle__adhoc"]["reward_stats"]["correct"] != {"1": [trial.name]}:
        raise ValueError("job summary points to an unexpected trial or score")
    requests = archive_log(trial)
    evidence = check_http(requests, read_lines(trial / "agent/oracle.txt"))
    check_collection(trial, result, requests)
    check_trial(trial, result, "oracle")
    return {"job_id": summary["id"], "trial_id": result["id"], "correct": 1, **evidence}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check_job(args.job)))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Harbor HTTP control failed: {exc}\n")
