"""Plan T03 offline, or explicitly run serial single-Trial Jobs and write a Markdown report."""

import argparse
import json
import math
import random
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime

from analysis.batch_t03 import audit_attempt, inputs, schedule, slot_config
from experiments import snapshots
from analysis.check_t03_job import TASK
from analysis.observe_t03 import VERSION
from analysis.report_t03 import save_json, write_report
from experiments.codex import run as codex
from experiments.native import ROOT
from experiments.openrouter import usage
from experiments.pilot.archive import digest
from experiments.run import AGENTS


@contextmanager
def serial_batch(reports):
    """Two terminals must not accidentally overlap batches in the same checkout."""
    import fcntl

    reports.mkdir(parents=True, exist_ok=True)
    with (reports / ".batch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("A T03 batch is already running in this checkout") from None
        yield


def pin(name):
    import yaml

    path = ROOT / "experiments" / name / "job.yaml"
    raw = path.read_bytes()
    job = yaml.safe_load(raw)
    launcher = AGENTS[name]
    launcher.check_scope(job)
    agent, = job["agents"]
    provider, model = agent["model_name"].split("/", 1)
    return {
        "model": model, "provider": provider, "version": agent["kwargs"]["version"],
        "harness": "codex" if launcher is codex else launcher.harness,
        "adapter": agent["import_path"], "task_path": job["tasks"][0]["path"],
        "job_sha256": digest(raw), "allowed_hosts": agent["extra_allowed_hosts"],
        "disable_web_search": agent["kwargs"].get("disable_web_search"), "reasoning": None,
        "protocol": agent.get("model_api_format", "responses"),
    }


def plan(names, rounds, seed, *, budget_usd=None, measure=True, fixed=False):
    if type(rounds) is not int or rounds < 1:
        raise ValueError("rounds must be a positive integer")
    if not names or len(set(names)) != len(names) or set(names) - AGENTS.keys():
        raise ValueError("select distinct T03 agents")
    if budget_usd is not None and (not math.isfinite(budget_usd) or budget_usd <= 0):
        raise ValueError("budget must be positive and finite")
    rng = random.Random(seed)
    return {
        "schema": 1, "mode": "plan", "status": "planned", "task": TASK.name, "prompt": "P0",
        "path_metric": VERSION,
        "agents": {name: pin(name) for name in names}, "rounds": rounds, "seed": seed,
        "concurrency": 1, "timeout_sec": 300, "budget_usd": budget_usd,
        "measure_openrouter": measure, "inputs": inputs(randomized=not fixed),
        **({} if fixed else {"snapshots": snapshots.rounds(seed, rounds)}),
        "order": [rng.sample(names, len(names)) for _ in range(rounds)], "attempts": [],
    }


def launch(name, on_job, meter, snapshot):
    kwargs = {"meter": meter} if meter is not None else {}
    return AGENTS[name].run(live=True, on_job=on_job, snapshot=snapshot, **kwargs)


def execute(manifest, directory, run_one):
    """Called only by the explicit paid CLI branch. No automatic retries or resume."""
    directory.mkdir(parents=True, exist_ok=False)
    manifest.update(mode="live", status="running", batch_id=directory.name, started_at=datetime.now(UTC).isoformat())
    path = directory / "manifest.json"
    save_json(path, manifest)
    rows = []
    meter = usage.Meter() if manifest["measure_openrouter"] else None
    try:
        for slot in schedule(manifest):
            name = slot["agent"]
            if (inputs(randomized="snapshots" in manifest) != manifest["inputs"]
                    or pin(name) != manifest["agents"][name]):
                manifest["status"] = "configuration_changed"
                break
            config = slot_config(manifest, slot)
            print(f"Round {slot['round']}/{manifest['rounds']} · {slot['position']} · {name}", flush=True)
            active = meter if config["provider"] == "openrouter" else None
            if active is not None:
                active.delta = None
            attempt = dict(slot)
            start = time.monotonic()

            def on_job(job):
                if "job" in attempt:
                    raise RuntimeError("duplicate launch")
                attempt.update(job=job.name, started_at=datetime.now(UTC).isoformat())
                manifest["attempts"].append(attempt)
                save_json(path, manifest)

            try:
                code = run_one(name, on_job, active, config.get("snapshot"))
            except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
                # Never serialize subprocess errors, prompts, or secret-bearing output.
                code = 1
                if "credential detected" in str(exc):
                    attempt["blocked"] = True
            if "job" not in attempt:
                manifest.update(status="launch_failed", stopped_at=slot)
                break
            attempt.update(elapsed_seconds=round(time.monotonic() - start, 3),
                           finished_at=datetime.now(UTC).isoformat(), exit_code=code)
            if active is not None:
                attempt["usage_delta_usd"] = active.delta
                if active.delta is None:
                    manifest["status"] = "usage_unsettled"
            row = audit_attempt(attempt, config)
            for key in ("job_id", "trial_id", "task_digest"):
                attempt[key] = row.get(key)
            rows.append(row)
            if row["status"] == "pending":
                manifest["status"] = "needs_review"
            budget = manifest["budget_usd"]
            if budget is not None and len(rows) < manifest["rounds"] * len(manifest["agents"]):
                costs = [r.get("usage_delta_usd") if r.get("usage_delta_usd") is not None
                         else r.get("estimated_usd") for r in rows]
                if None in costs or math.fsum(costs) >= budget:
                    manifest["status"] = "cost_unknown" if None in costs else "budget_reached"
            save_json(path, manifest)
            if manifest["status"] != "running":
                break
        else:
            manifest["status"] = "complete"
    finally:
        if manifest["status"] == "running":
            manifest["status"] = "interrupted"
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        save_json(path, manifest)
        if len(rows) < len(manifest["attempts"]):
            attempt = manifest["attempts"][-1]
            rows.append(audit_attempt(attempt, slot_config(manifest, attempt)))
        final = directory.with_name(f"{directory.name}.md") if manifest["status"] == "complete" else None
        write_report(directory, manifest, rows, final_path=final)
        print(f"{manifest['status']} · {final or directory / 'report.md'}")
    return 0 if manifest["status"] == "complete" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--rounds", type=int, required=True, help="one trial per combination per round")
    parser.add_argument("--agents", choices=list(AGENTS), nargs="+", default=list(AGENTS))
    parser.add_argument("--seed", type=int, default=0, help="reproduce ordering and per-round snapshots")
    parser.add_argument("--fixed-snapshot", action="store_true", help="use the original calibration fixture")
    parser.add_argument("--budget-usd", type=float, help="stop before the next trial if reached or cost unknown")
    parser.add_argument("--measure-openrouter", action=argparse.BooleanOptionalAction, default=True,
                        help="with --run, sample dedicated OpenRouter key usage around each routed job (default: on)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="plan only, no Docker or API (default)")
    mode.add_argument("--run", action="store_true", help="start the selected billable trials, serially")
    args = parser.parse_args(argv)
    try:
        manifest = plan(args.agents, args.rounds, args.seed, budget_usd=args.budget_usd,
                        measure=args.measure_openrouter, fixed=args.fixed_snapshot)
    except (OSError, ValueError, KeyError, ImportError) as exc:
        parser.error(str(exc))
    if not args.run:
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
        return 0
    name = f"t03-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    with serial_batch(ROOT / "reports"):
        return execute(manifest, ROOT / "reports" / name, launch)


if __name__ == "__main__":
    raise SystemExit(main())
