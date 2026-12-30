"""Stage the isolated T03 task for Antigravity CLI."""

from pathlib import Path

from experiments.native import prepare_task
from experiments.openrouter.config import HOST, Harness

HERE = Path(__file__).resolve().parent
HARNESS = Harness(
    here=HERE, harness="antigravity-cli", executable="agy", adapter="CheckedGemini",
    vendor="google", base_url="https://openrouter.ai/api/v1",
    protocol="openai_chat_completions", token_env="AGY_LLM_GATEWAY_API_KEY",
)
DESTINATION = HARNESS.destination


def prepare(destination=DESTINATION):
    return prepare_task(destination, HOST)


if __name__ == "__main__":
    print(f"{DESTINATION}  snapshot_sha256={prepare()}")
