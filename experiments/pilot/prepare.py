"""Stage a self-contained T03 HTTP control without launching Harbor or Docker."""

import json
import shutil
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.check_t03_job import TASK
from analysis.run_t03 import FIXTURES
from .archive import Archive, TOPLIST

HERE = Path(__file__).resolve().parent
DESTINATION = HERE.parents[1] / "private" / "pilot" / TASK.name
ORIGIN = "http://127.0.0.1:8080"


def replace_once(text, marker, replacement):
    if text.count(marker) != 1:
        raise ValueError(f"T03 template changed at {marker!r}")
    return text.replace(marker, replacement)


def check_snapshot(raw, expected):
    archive = Archive(raw)
    result = archive.query(TOPLIST, {
        "list_date": "2026-12-01", "period_type": "day", "tag": "l:chinese", "limit": "10",
    })
    answer = [{"rank": item["rank"], "gallery_id": item["gallery_id"]} for item in result["items"]]
    # Compare with the independent, checked-in reference. Never generate a new truth.
    if json.dumps(answer, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("snapshot and T03 reference disagree")
    return archive.sha256


def task_config(sha256):
    text = (TASK / "task.toml").read_text(encoding="utf-8")
    text = replace_once(text, '[solution.env]\nT03_SNAPSHOT = "/solution/toplist.json"\n\n', "")
    check = tomllib.loads(text)["environment"]["healthcheck"]["command"]
    probe = f"""python3 -I - <<'PY'
from http.client import HTTPConnection
client = HTTPConnection("127.0.0.1", 8080, timeout=3)
client.request("GET", "/healthz")
response = client.getresponse()
if response.status != 200 or response.read() != b"{sha256}":
    raise SystemExit("archive snapshot mismatch")
PY
"""
    return replace_once(text, check, check.rstrip() + " &&\n" + probe)


def stage(directory):
    site = directory / "environment/archive"
    site.mkdir(parents=True)
    (directory / "solution").mkdir()
    (directory / "tests").mkdir()
    for name in ("test.sh", "evaluate.py", "expected.json"):
        shutil.copy(TASK / "tests" / name, directory / "tests" / name)
    raw = (FIXTURES / "toplist.json").read_bytes()
    sha256 = check_snapshot(raw, json.loads((directory / "tests/expected.json").read_bytes()))
    (site / "toplist.json").write_bytes(raw)
    for name in ("archive.py", "Dockerfile"):
        shutil.copy(HERE / name, site / name)
    shutil.copy(HERE / "docker-compose.yaml", directory / "environment")
    shutil.copy(TASK / "environment/Dockerfile", directory / "environment")
    (directory / "environment/.dockerignore").write_text("*\n", encoding="ascii")
    shutil.copy(HERE / "solve.sh", directory / "solution")
    instruction = (TASK / "instruction.md").read_text(encoding="utf-8")
    (directory / "instruction.md").write_text(
        replace_once(instruction, "ehentai-toplist-archive.com", ORIGIN), encoding="utf-8"
    )
    (directory / "task.toml").write_text(task_config(sha256), encoding="utf-8")
    return sha256


def prepare(destination=DESTINATION, *, build=stage):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / TASK.name
        sha256 = build(staged)
        if destination.is_symlink():
            raise ValueError("refusing a symlinked task directory")
        if not destination.exists():
            staged.rename(destination)
        else:
            # Do not merge stale inputs, caches or extra solution files into a new trial.
            def contents(directory):
                files = {}
                for path in directory.rglob("*"):
                    if path.is_symlink() or not (path.is_dir() or path.is_file()):
                        raise ValueError(f"unexpected file in task: {path}")
                    if path.is_file():
                        files[path.relative_to(directory)] = (path.read_bytes(), path.stat().st_mode & 0o111)
                return files

            if contents(staged) != contents(destination):
                raise ValueError(f"move the previous task aside before staging: {destination}")
    return sha256


if __name__ == "__main__":
    print(f"{DESTINATION}  snapshot_sha256={prepare()}")
