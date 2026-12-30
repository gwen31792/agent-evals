"""One T03 Antigravity CLI calibration. Only --run uses the local API key."""

from experiments.openrouter.run import launch, main
from .prepare import HARNESS, prepare


def run(live=False, smoke_only=False):
    return launch(HARNESS, prepare, live=live, smoke_only=smoke_only)


if __name__ == "__main__":
    raise SystemExit(main(run, __doc__))
