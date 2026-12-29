#!/bin/sh
set -eu

app_dir=${1:-/app}
verifier_dir=${2:-/logs/verifier}
mkdir -p "$verifier_dir"
rm -f "$verifier_dir/reward.json" "$verifier_dir/diagnostics.json"

# A valid zero score exits successfully. A grading error must stop before writing a reward.
result=$(python3 -I "$(dirname "$0")/evaluate.py" "$app_dir/answer.json")
exec python3 -I - "$verifier_dir" "$result" <<'PY'
import json
import sys
from pathlib import Path

directory = Path(sys.argv[1])
details = json.loads(sys.argv[2])
correct = details.pop("correct")
if type(correct) is not int or correct not in (0, 1):
    raise SystemExit("grading failed: invalid correct value")
if details:
    (directory / "diagnostics.json").write_text(json.dumps(details) + "\n", encoding="utf-8")
pending = directory / "reward.json.tmp"
pending.write_text(json.dumps({"correct": correct}) + "\n", encoding="utf-8")
pending.replace(directory / "reward.json")
PY
