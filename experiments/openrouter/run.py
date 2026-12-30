"""Launch a checked-in OpenRouter Job with isolated credentials."""

import argparse
import json
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.native import ROOT, harbor_env
from .config import PLACEHOLDER


def launch(profile, prepare, *, live=False, smoke_only=False, on_job=None, meter=None, snapshot=None):
    if live and smoke_only:
        raise ValueError("select either --run or --smoke")
    checked = profile.load_job()
    name = profile.here.name
    env = harbor_env() | {"OPENROUTER_API_KEY": PLACEHOLDER}
    if smoke_only:
        return subprocess.run([sys.executable, "-m", "experiments.openrouter.preflight", name],
                              cwd=ROOT, env=env).returncode

    config = profile.job_path
    if snapshot is not None:
        from experiments.snapshots import prepare_config
        config = prepare_config(checked, snapshot, ROOT)
    else:
        prepare()
    job_name = f"t03-{name}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}"
    job = ROOT / "jobs" / job_name
    if job.exists() or job.is_symlink():
        raise FileExistsError(job)
    command = [Path(sys.executable).with_name("harbor"), "run", "--config",
               config.relative_to(ROOT), "--job-name", job_name]
    if not live:
        return subprocess.run([*command, "--dry-run"], cwd=ROOT, env=env).returncode

    print(f"Job: jobs/{job_name}", flush=True)
    # Token and optional usage baseline stay in this host-only temporary directory.
    with TemporaryDirectory(prefix="t03-openrouter-") as directory:
        auth = Path(directory) / "token"
        env.update(T03_LIVE=profile.executable, T03_AUTH_PATH=str(auth))
        if meter is not None:
            meter.prepare(auth)
            env["T03_MEASURE_USAGE"] = "1"
        if on_job:
            on_job(job)
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True)
        if not auth.is_file() or not (key := auth.read_bytes()):
            raise RuntimeError("Harbor stopped before key injection. Check the private setup logs and .env")
        if any(key in p.read_bytes() for p in job.rglob("*") if not p.is_symlink() and p.is_file()):
            raise RuntimeError("credential detected in private job output. Do not share")
        if meter is not None:
            meter.finish(auth, key.decode("ascii"))
    if result.returncode or not (job / "result.json").is_file():
        raise RuntimeError(f"Harbor failed (exit {result.returncode}). Inspect private logs before retrying")
    from analysis.check_t03_openrouter import check_job

    print(json.dumps(check_job(job, profile), ensure_ascii=False, indent=2))
    return 0


def main(run, description):
    parser = argparse.ArgumentParser(description=description, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="check this Job without inference")
    mode.add_argument("--smoke", action="store_true", help="probe the CLI using local fixtures")
    mode.add_argument("--run", action="store_true", help="start ONE billable trial")
    args = parser.parse_args()
    return run(live=args.run, smoke_only=args.smoke)
