"""Stage T03 with a clean image for Harbor's pinned Codex installation."""

from pathlib import Path

from analysis.check_t03_job import TASK
from experiments.pilot import prepare as pilot

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DESTINATION = ROOT / "private/codex-auto" / TASK.name
MODEL = "gpt-6.3-astra"
VERSION = "0.180.0"
ADAPTER = "experiments.codex.agent:CheckedCodex"


def stage(directory):
    snapshot = pilot.stage(directory)
    config = directory / "task.toml"
    # Harbor runs the health check and agent.setup() under the baseline.
    # agent.run() needs an explicit override: extra_allowed_hosts alone
    # cannot tighten a public baseline.
    text = pilot.replace_once(
        config.read_text(encoding="utf-8"), 'network_mode = "no-network"', 'network_mode = "public"',
    )
    text = pilot.replace_once(
        text, '[agent]\nuser = "agent"\ntimeout_sec = 60',
        '[agent]\nuser = "agent"\ntimeout_sec = 300\n'
        'network_mode = "allowlist"\nallowed_hosts = ["api.openai.com"]',
    )
    # A separate verifier otherwise inherits the public setup policy.
    text = pilot.replace_once(text, "[verifier]\n", '[verifier]\nnetwork_mode = "no-network"\n')
    config.write_text(text + """
[verifier.environment]
network_mode = "no-network"
workdir = "/app"
cpus = 1
memory_mb = 512
""", encoding="utf-8")
    return snapshot


def prepare(destination=DESTINATION):
    return pilot.prepare(destination, build=stage)


if __name__ == "__main__":
    print(f"{DESTINATION}  snapshot_sha256={prepare()}")
