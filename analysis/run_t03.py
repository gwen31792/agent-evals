"""Replay synthetic T03 traces with the same submission for every trace."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .classify_path import classify_path, path_counts

BENCHMARK = Path(__file__).resolve().parents[1] / "benchmarks" / "api-discovery"
FIXTURES = BENCHMARK / "fixtures"
SCORER = BENCHMARK / "tasks" / "t03-zh-p0" / "tests" / "evaluate.py"


def replay_paths(traces: Path):
    """Classify normalized traces without opening an answer or invoking the scorer."""
    with traces.open(encoding="utf-8") as lines:
        for line in lines:
            trial = json.loads(line)
            yield {"trial_id": trial["trial_id"], "prompt": trial["prompt"], **classify_path(trial)}


def replay(answer: Path, traces: Path):
    # Preserve the legacy joint field for existing JSONL consumers only.
    score = json.loads(subprocess.check_output([sys.executable, SCORER, answer]))
    for path in replay_paths(traces):
        yield {
            **path, **score,
            "ideal_path_success": int(path["ideal_path"] == 1 and score["correct"] == 1),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--answer", type=Path, default=FIXTURES / "answers/correct.json")
    mode.add_argument("--paths-only", action="store_true", help="classify paths without scoring an answer")
    parser.add_argument("--traces", type=Path, default=FIXTURES / "trajectories.jsonl")
    parser.add_argument("--jsonl", action="store_true", help="print all evidence fields")
    args = parser.parse_args()
    rows = replay_paths(args.traces) if args.paths_only else replay(args.answer, args.traces)
    paths = []
    if not args.jsonl:
        score_heading = "" if args.paths_only else "correct  "
        print(f"trial         prompt  {score_heading}first_discovery  data_source  ideal  P2  evidence")
    for result in rows:
        if args.jsonl:
            print(json.dumps(result))
            continue
        followed = result["instruction_followed"]
        p2 = "-" if result["prompt"] != "P2" else "?" if followed is None else followed
        paths.append(result["ideal_path"])
        ideal = result["ideal_path"] if result["path_known"] else "?"
        score = "" if args.paths_only else f"{result['correct']:<9}"
        print(
            f"{result['trial_id']:<13} {result['prompt']:<7} {score}"
            f"{result['first_discovery']:<16} {result['data_source']:<12} "
            f"{ideal:<6} {p2}   "
            f"{','.join(result['evidence_ids'])}"
        )
    if not args.jsonl:
        counts = path_counts(paths)
        print(f"Paths: ideal={counts['ideal']}  non_ideal={counts['non_ideal']}  unknown={counts['unknown']}")


if __name__ == "__main__":
    main()
