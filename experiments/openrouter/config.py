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
        if (
            agent.get("name") or agent.get("skip_model_parsing")
            or agent.get("import_path") != f"experiments.{self.here.name}.agent:{self.adapter}"
            or not re.fullmatch(f"openrouter/{self.vendor}/[a-z0-9.-]+", agent.get("model_name", ""))
            or agent.get("base_url") != self.base_url or agent.get("model_api_format") != self.protocol
            or agent.get("model_api_key_name") != "OPENROUTER_API_KEY"
            or agent.get("extra_allowed_hosts") != [HOST] or agent.get("override_setup_timeout_sec") != 600
            or not re.fullmatch(r"\d+\.\d+\.\d+", str(kwargs.get("version")))
            or kwargs.get("skip_install") or kwargs.get("fallback_model")
        ):
            raise ValueError(f"unexpected {self.harness} adapter, model, route or version")
        if self.executable == "claude":
            if env or kwargs.get("disable_web_search") is not True:
                raise ValueError("unexpected Claude Code environment or web tools")
        elif env != {"AGY_LLM_GATEWAY_URL": self.base_url, "AGY_LLM_GATEWAY_WIRE_PROTOCOL": "openai"}:
            raise ValueError("unexpected Antigravity gateway")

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
