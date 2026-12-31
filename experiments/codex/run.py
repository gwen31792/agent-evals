"""One T03 Codex calibration. Only --run uses the local API key."""

import argparse
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments import native
from experiments.native import harbor_env, local_key as read_local_key
from .prepare import ADAPTER, DESTINATION, HERE, HOST, MODEL, ROOT, VERSION


def check_scope(job):
    agents = job["agents"]
    if (
        job["tasks"] != [{"path": DESTINATION.relative_to(ROOT).as_posix()}]
        or job["n_samples"] != 1 or job["n_concurrent_trials"] != 1
        or job["retry"] != {"max_retries": 0}
        or job.get("artifacts") or job.get("datasets") or job["environment"] != {"type": "docker", "delete": True}
        or len(agents) != 1 or agents[0].get("name") is not None
        or agents[0].get("import_path") != ADAPTER
        or agents[0]["model_name"] != f"openai/{MODEL}"
        or agents[0]["extra_allowed_hosts"] != native.allowed_hosts(HOST)
        or agents[0]["kwargs"]["version"] != VERSION
        or agents[0]["kwargs"].get("skip_install", False) is not False
        or agents[0]["kwargs"]["disable_web_search"] is not True
    ):
        raise ValueError("expected exactly one restricted T03 Codex trial")


def local_key():
    return read_local_key("OPENAI_API_KEY")


def fill_auth():
    """Called by the host-side adapter only after the same-container check."""
    path = Path(os.environ["CODEX_AUTH_JSON_PATH"])
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or path.read_bytes() != b"{}":
        raise ValueError("missing private, empty authentication placeholder")
    key = local_key()
    path.write_text(json.dumps({"OPENAI_API_KEY": key}), encoding="utf-8")


def smoke():
    subprocess.run(
        [sys.executable, "-m", "experiments.codex.preflight"],
        cwd=ROOT, env=harbor_env(), check=True,
    )


def run(live=False, smoke_only=False, *, on_job=None, task="t03", grading=None):
    import yaml

    config = HERE / "job.yaml"
    if live and smoke_only:
        raise ValueError("select either --run or --smoke")
    checked = yaml.safe_load(config.read_text(encoding="utf-8"))
    check_scope(checked)
    if smoke_only:
        smoke()
        return 0
    if not live:
        return native.validate_plan(checked, HOST, task)
    path, grading = native.live_task(task, HOST, grading)
    name = f"{task}-codex-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    job = ROOT / "jobs" / name
    if job.exists() or job.is_symlink():
        raise FileExistsError(job)
    command = [Path(sys.executable).with_name("harbor"), "run", "--config",
               config.relative_to(ROOT), "--path", path, "--job-name", name]
    print(f"Job: jobs/{name}", flush=True)

    # Pass a file path, not the key, through Harbor and Docker command lines.
    # Do not reuse the macOS Codex login, endpoint overrides or a personal config.
    env = harbor_env()
    with TemporaryDirectory(prefix="t03-auth-") as directory:
        auth = Path(directory) / "auth.json"
        # Harbor checks that the path exists before setup. Only CheckedCodex.run
        # may fill it, once setup and the probe have succeeded.
        with auth.open("x", encoding="utf-8") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write("{}")
        env["CODEX_AUTH_JSON_PATH"] = str(auth)
        env["T03_LIVE"] = "1"
        if on_job:
            on_job(job)
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True)
        if job.is_dir():
            grading.save(job)
        key = json.loads(auth.read_bytes()).get("OPENAI_API_KEY")
    # Keep raw CLI output and trial contents out of the public report.
    if not key:
        raise RuntimeError("Harbor stopped before API key injection; inspect the private setup logs")
    if any(key.encode() in p.read_bytes() for p in job.rglob("*")
           if not p.is_symlink() and p.is_file()):
        raise RuntimeError("credential detected in private job output; do not share")
    if result.returncode or not (job / "result.json").is_file():
        raise RuntimeError(f"Harbor failed (exit {result.returncode}); inspect private logs, do not retry")
    stats = json.loads((job / "result.json").read_bytes())["stats"]
    if stats["n_completed_trials"] != 1 or stats["n_errored_trials"] or stats["n_retries"]:
        raise RuntimeError("unexpected Harbor outcome; inspect private logs, do not retry")
    from analysis.check_t03_codex import check_job

    report = check_job(job)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["tool_host_failures"] > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--smoke", action="store_true", help="exercise the CLI without a model")
    group.add_argument("--run", action="store_true", help="start one billable Codex trial")
    args = parser.parse_args()
    sys.exit(run(live=args.run, smoke_only=args.smoke))
