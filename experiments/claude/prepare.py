"""Stage the isolated T03 task for Claude Code."""

from pathlib import Path

from experiments.native import prepare_task
from experiments.openrouter.config import HOST, Harness

HERE = Path(__file__).resolve().parent
HARNESS = Harness(
    here=HERE, harness="claude-code", executable="claude", adapter="CheckedClaude",
    vendor="anthropic", base_url="https://openrouter.ai/api",
    protocol="anthropic_messages", token_env="ANTHROPIC_AUTH_TOKEN", disable_web=True,
)
DESTINATION = HARNESS.destination


def prepare(destination=DESTINATION):
    return prepare_task(destination, HOST)


if __name__ == "__main__":
    print(f"{DESTINATION}  snapshot_sha256={prepare()}")
