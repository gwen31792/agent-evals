"""Read a harness's checked-in Job and validate its T03 execution boundaries."""

import re
from dataclasses import dataclass
from pathlib import Path

from analysis.check_t03_job import TASK
from experiments.native import ROOT

HOST = "openrouter.ai"
PLACEHOLDER = "t03-no-live-credential"


@dataclass(frozen=True)
class Harness:
    here: Path
    harness: str
    executable: str
    adapter: str
    vendor: str
    base_url: str
    protocol: str
    token_env: str
    disable_web: bool = False

    def prepare(self, destination=None):
        from experiments.native import prepare_task

        return prepare_task(destination or self.destination, HOST)

    def run(self, live=False, smoke_only=False, *, on_job=None, meter=None, snapshot=None):
        from .run import launch

        return launch(self, self.prepare, live=live, smoke_only=smoke_only, on_job=on_job, meter=meter,
                      snapshot=snapshot)

    @property
    def job_path(self):
        return self.here / "job.yaml"

    @property
    def destination(self):
        return ROOT / "private" / self.here.name / TASK.name

    def check_agent(self, agent):
        """Check both static YAML and saved Harbor records without loading credentials."""
        kwargs = agent.get("kwargs", {})
        env = agent.get("env", {})
        version = kwargs.get("version")
        pin = {"opencode": r"2\.\d+\.\d+", "dsh": r"\d+\.\d+\.\d+(?:-rc\.\d+)?"}.get(
            self.executable, r"\d+\.\d+\.\d+",
        )
        expected_kwargs = {"version": version}
        if self.disable_web:
            expected_kwargs["disable_web_search"] = True
        expected_env = ({"AGY_LLM_GATEWAY_URL": self.base_url, "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai"}
                        if self.executable == "agy" else {})
        if (
            agent.get("name") or agent.get("skip_model_parsing")
            or agent.get("import_path") != f"experiments.{self.here.name}.agent:{self.adapter}"
            or not re.fullmatch(f"openrouter/{self.vendor}/[a-z0-9.-]+", agent.get("model_name", ""))
            or agent.get("base_url") != self.base_url or agent.get("model_api_format") != self.protocol
            or agent.get("model_api_key_name") != "OPENROUTER_API_KEY"
            or agent.get("extra_allowed_hosts") != [HOST]
            or agent.get("override_setup_timeout_sec") != 600
            or not isinstance(version, str) or not re.fullmatch(pin, version)
            or kwargs != expected_kwargs or env != expected_env
        ):
            raise ValueError(f"unexpected {self.harness} adapter, model, route or version")

    def check_scope(self, job):
        if (
            job.get("schema_version") != 2
            or job.get("tasks") != [{"path": self.destination.relative_to(ROOT).as_posix()}]
            or len(job.get("agents", [])) != 1 or job.get("datasets")
            or job.get("n_samples") != 1 or job.get("n_concurrent_trials") != 1
            or job.get("retry") != {"max_retries": 0}
            or job.get("environment") != {"type": "docker", "delete": True}
            or job.get("artifacts") != [{"service": "archive", "source": "/tmp/requests.jsonl",
                                        "destination": "archive/requests.jsonl"}]
        ):
            raise ValueError(f"expected exactly one restricted T03 {self.harness} trial")
        self.check_agent(job["agents"][0])

    def load_job(self):
        import yaml

        job = yaml.safe_load(self.job_path.read_text(encoding="utf-8"))
        self.check_scope(job)
        return job
