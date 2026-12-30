"""Stage T03 with a clean image for Harbor's pinned Codex installation."""

from pathlib import Path

from analysis.check_t03_job import TASK
from experiments.native import ROOT, prepare_task

HERE = Path(__file__).resolve().parent
HOST = "api.openai.com"
DESTINATION = ROOT / "private/codex-auto" / TASK.name
MODEL = "gpt-6.3-astra"
VERSION = "0.180.0"
ADAPTER = "experiments.codex.agent:CheckedCodex"


def prepare(destination=DESTINATION):
    return prepare_task(destination, HOST)


if __name__ == "__main__":
    print(f"{DESTINATION}  snapshot_sha256={prepare()}")
