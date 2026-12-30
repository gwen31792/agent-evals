"""Audit the two T03 Harbor controls from a saved job, without running Docker."""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .run_t03 import SCORER

TASK = SCORER.parents[1]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_artifacts(trial, *, missing_answer, snapshot=None):
    artifacts = trial / "artifacts"
    app = artifacts / "app"
    manifest = read_json(artifacts / "manifest.json")
    for name in ("answer.json", "answer.sha256"):
        entries = [entry for entry in manifest if entry["source"] == f"/app/{name}"]
        if len(entries) != 1:
            raise ValueError(f"expected one manifest entry for {name}")
        entry = entries[0]
        missing = missing_answer and name == "answer.json"
        path = app / name
        file_ok = not path.exists() if missing else path.is_file()
        if (
            entry["destination"] != f"artifacts/app/{name}"
            or entry.get("service") not in (None, "main")
            or entry["type"] != "file"
            or entry["status"] != ("failed" if missing else "ok")
            or path.is_symlink()
            or not file_ok
        ):
            raise ValueError(f"artifact mismatch for {name}: {entry['status']}")

    # Replay from the host copy. A failed download alone never proves omission.
    with TemporaryDirectory() as output:
        script = SCORER.with_name("test.sh")
        if snapshot is not None:
            # Keep the checked-in scorer, but use this round's independent reference.
            shutil.copy(SCORER, output)
            script = Path(shutil.copy(script, output))
            (Path(output) / "expected.json").write_bytes(snapshot.truth)
        replay = subprocess.run(
            [script, app, output],
            env={**os.environ, "T03_RECEIPT": str(app / "answer.sha256")},
            capture_output=True,
            text=True,
        )
        if replay.returncode:
            raise ValueError(f"local verification failed: {replay.stderr.strip()}")
        return read_grade(Path(output))


def read_grade(directory):
    reward = read_json(directory / "reward.json")
    if type(reward["correct"]) is not int:
        raise ValueError("expected an integer correct score")
    diagnostics = directory / "diagnostics.json"
    return reward, read_json(diagnostics) if diagnostics.exists() else None


def check_trial(trial, result, agent):
    if result["exception_info"] is not None:
        error = result["exception_info"]["exception_type"]
        log = trial / "verifier/test-stdout.txt"
        if log.is_file() and "artifact transfer failed:" in log.read_text(encoding="utf-8"):
            raise ValueError(f"artifact transfer failed ({error})")
        raise ValueError(error)
    if result["verifier_environment_mode"] != "separate" or result["reward_valid"] is not True:
        raise ValueError("invalid reward or shared verifier")

    reward = {"correct": int(agent == "oracle")}
    diagnostics = {"reason": "missing_file"} if agent == "nop" else None
    if result["verifier_result"]["rewards"] != reward:
        raise ValueError("unexpected Harbor reward")
    if read_grade(trial / "verifier") != (reward, diagnostics):
        raise ValueError("unexpected verifier reward or diagnosis")
    if check_artifacts(trial, missing_answer=agent == "nop") != (reward, diagnostics):
        raise ValueError("saved artifacts disagree with the recorded grade")


def check_job(job: Path):
    summary = read_json(job / "result.json")
    trials = {}
    seen_ids = set()
    for path in sorted(job.glob("*/result.json")):
        result = read_json(path)
        trial = path.parent
        agent = result["agent_info"]["name"]
        trial_id = result["id"]
        if (
            result["config"]["job_id"] != summary["id"]
            or result["task_name"] != TASK.name
            or result["trial_name"] != trial.name
            or agent not in ("oracle", "nop")
            or agent in trials
            or not trial_id
            or trial_id in seen_ids
        ):
            raise ValueError(f"unexpected or duplicate trial: {trial.name} ({trial_id})")
        try:
            check_trial(trial, result, agent)
        except (KeyError, OSError, TypeError, ValueError) as exc:
            raise ValueError(f"{agent} {trial_id} ({trial.name}): {exc}") from exc
        seen_ids.add(trial_id)
        trials[agent] = (trial_id, trial)
    if (
        trials.keys() != {"oracle", "nop"}
        or not summary["finished_at"]
        or summary["n_total_trials"] != 2
        or summary["stats"]["n_completed_trials"] != 2
        or summary["stats"]["n_errored_trials"] != 0
    ):
        raise ValueError("expected a finished job with one successful trial per control")
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    try:
        trials = check_job(args.job)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Harbor check failed: {exc}\n")
    for agent, grade in (("oracle", "correct=1"), ("nop", "correct=0 missing_file")):
        trial_id, path = trials[agent]
        print(f"{agent:<6} {trial_id} {grade}  {path}")
