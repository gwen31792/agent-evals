"""Audit transferred submissions against the frozen production reference."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.questions import PROMPTS, TEMPLATE

SCORER = TEMPLATE / "tests/evaluate.py"
TASK = PROMPTS / "t03-zh-p0"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_artifacts(trial, *, missing_answer, grading):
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
        shutil.copy(SCORER, output)
        script = Path(shutil.copy(script, output))
        (Path(output) / "expected.json").write_bytes(grading.truth)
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
