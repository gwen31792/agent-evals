"""Replay synthetic T03 traces with the same submission for every trace."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .classify_path import classify_path

BENCHMARK = Path(__file__).resolve().parents[1] / "benchmarks" / "api-discovery"
FIXTURES = BENCHMARK / "fixtures"
SCORER = BENCHMARK / "tasks" / "t03-zh-p0" / "tests" / "evaluate.py"


def replay(answer: Path, traces: Path):
    # Use exactly the standalone scorer interface. The trace cannot set the score.
    score = json.loads(subprocess.check_output([sys.executable, SCORER, answer]))
    with traces.open(encoding="utf-8") as lines:
        for line in lines:
            trial = json.loads(line)
            path = classify_path(trial)
            yield {
                "trial_id": trial["trial_id"],
                "prompt": trial["prompt"],
                **score,
                **path,
                "ideal_path_success": int(path["ideal_path"] == 1 and score["correct"] == 1),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--answer", type=Path, default=FIXTURES / "answers/correct.json")
    parser.add_argument("--traces", type=Path, default=FIXTURES / "trajectories.jsonl")
    parser.add_argument("--jsonl", action="store_true", help="print all evidence fields")
    args = parser.parse_args()
    if not args.jsonl:
        print("trial         prompt  correct  first_discovery  data_source  ideal  success  P2  evidence")
    for result in replay(args.answer, args.traces):
        if args.jsonl:
            print(json.dumps(result))
            continue
        followed = result["instruction_followed"]
        p2 = "-" if result["prompt"] != "P2" else "?" if followed is None else followed
        ideal = result["ideal_path"] if result["path_known"] else "?"
        print(
            f"{result['trial_id']:<13} {result['prompt']:<7} {result['correct']:<8} "
            f"{result['first_discovery']:<16} {result['data_source']:<12} "
            f"{ideal:<6} {result['ideal_path_success']:<8} {p2}   "
            f"{','.join(result['evidence_ids'])}"
        )


if __name__ == "__main__":
    main()
