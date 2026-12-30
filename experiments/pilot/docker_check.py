"""Run or recheck the standalone three-container T03 smoke test. No Harbor or model."""

import argparse
import json
import os
import subprocess
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.check_t03_http import check_http, read_lines
from analysis.check_t03_job import TASK, read_grade, read_json
from .prepare import DESTINATION, HERE, prepare


def check_outputs(run):
    evidence = check_http(read_lines(run / "requests.jsonl"), read_lines(run / "client.jsonl"))
    if any((run / name).is_symlink() for name in ("answer.json", "answer.sha256")):
        raise ValueError("unexpected symlink in submission")
    with TemporaryDirectory() as out:
        subprocess.run(
            [TASK / "tests/test.sh", run, out],
            env=os.environ | {"T03_RECEIPT": str(run / "answer.sha256")}, check=True,
        )
        replay = read_grade(Path(out))
        if replay != ({"correct": 1}, None) or read_grade(run / "verifier") != replay:
            raise ValueError("control failed independent grading")
    return {"correct": 1, **evidence}


def check_network(containers):
    if (
        len({containers[name]["id"] for name in ("archive", "main", "verifier")}) != 3
        or containers["archive"]["network"] != "none" or containers["verifier"]["network"] != "none"
        or containers["main"]["network"] != "container:" + containers["archive"]["id"]
    ):
        raise ValueError("unexpected Docker network configuration")


def check_run(run):
    metadata = read_json(run / "run.json")
    if metadata["kind"] != "standalone-docker" or not metadata["cleaned_at"]:
        raise ValueError("expected a completed standalone Docker run")
    check_network(metadata["containers"])
    evidence = check_outputs(run)
    if any(metadata[key] != value for key, value in evidence.items()):
        raise ValueError("saved evidence disagrees with run.json")
    return {"project": metadata["project"], **evidence}


def docker(*args, stdin=None):
    return subprocess.run(
        ["docker", *args], input=stdin, text=True, stdout=subprocess.PIPE, check=True,
    ).stdout


def inspect(container):
    template = '{{.Id}} {{.Image}} {{.HostConfig.NetworkMode}} {{len .Mounts}} {{len .HostConfig.PortBindings}}'
    cid, image, network, mounts, ports = docker("inspect", "-f", template, container).split()
    if mounts != "0" or ports != "0":
        raise ValueError("unexpected container mount or host port")
    return {"id": cid, "image": image, "network": network}


def start():
    prepare()
    config = tomllib.loads((DESTINATION / "task.toml").read_text(encoding="utf-8"))
    project = "t03-http-" + uuid.uuid4().hex[:16]
    run = DESTINATION.parent / "runs" / project
    run.mkdir(parents=True)
    print(f"Standalone Docker evidence: {run}", flush=True)

    def compose(*args, stdin=None):
        return docker(
            "compose", "-p", project, "-f", DESTINATION / "environment/docker-compose.yaml",
            "-f", HERE / "docker-check.yaml", *args, stdin=stdin,
        )

    metadata = {
        "kind": "standalone-docker", "project": project, "started_at": datetime.now(UTC).isoformat(),
        "docker": docker("version", "-f", "{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}").strip(),
        "compose": docker("compose", "version", "--short").strip(),
    }
    try:
        compose("up", "--build", "--pull", "never", "-d", "--wait", "--wait-timeout", "60")
        containers = {
            name: inspect(compose("ps", "-q", name).strip())
            for name in ("archive", "main", "verifier")
        }
        metadata["containers"] = containers
        check_network(containers)
        compose("exec", "-T", "main", "sh", "-c", config["environment"]["healthcheck"]["command"])
        client = (DESTINATION / "solution/solve.sh").read_text(encoding="utf-8")
        receipts = compose("exec", "-T", "main", "sh", "-s", stdin=client)
        (run / "client.jsonl").write_text(receipts, encoding="utf-8")
        compose("exec", "-T", "main", "sh", "-c", config["verifier"]["collect"][0]["command"])
        for name in ("answer.json", "answer.sha256"):
            compose("cp", f"main:/app/{name}", run / name)
        compose("stop", "-t", "2", "main")
        compose("cp", "archive:/tmp/requests.jsonl", run / "requests.jsonl")
        compose("cp", DESTINATION / "tests", "verifier:/tests")
        for name in ("answer.json", "answer.sha256"):
            compose("cp", run / name, f"verifier:/app/{name}")
        compose("exec", "-T", "-e", "T03_RECEIPT=/app/answer.sha256", "verifier", "sh", "/tests/test.sh")
        compose("cp", "verifier:/logs/verifier", run / "verifier")
        metadata.update(check_outputs(run))
    finally:
        compose("down", "-t", "2", "--rmi", "local")
        label = f"label=com.docker.compose.project={project}"
        if (
            docker("ps", "-aq", "--filter", label).strip()
            or docker("network", "ls", "-q", "--filter", label).strip()
        ):
            raise ValueError(f"resources remain for project {project}")
        metadata["cleaned_at"] = datetime.now(UTC).isoformat()
        (run / "run.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="build and run the Docker smoke test")
    mode.add_argument("--check", type=Path, help="replay saved evidence offline, without Docker")
    args = parser.parse_args()
    try:
        print(json.dumps(start() if args.run else check_run(args.check), indent=2))
    except (KeyError, OSError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Docker control failed: {exc}\n")
