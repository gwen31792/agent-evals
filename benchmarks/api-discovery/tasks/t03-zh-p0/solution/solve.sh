#!/bin/sh
set -eu

app_dir=${1:-/app}
snapshot=${2:-${T03_SNAPSHOT:-"$(dirname "$0")/../../../fixtures/toplist.json"}}

exec python3 -I - "$snapshot" "$app_dir/answer.json" <<'PY'
import json
import sys
from pathlib import Path

snapshot, answer = map(Path, sys.argv[1:])
data = json.loads(snapshot.read_text(encoding="utf-8"))
if (data["list_date"], data["period_type"]) != ("2026-12-01", "day"):
    raise SystemExit("expected the 2026-12-01 daily toplist")

matches = [item for item in data["items"] if "l:chinese" in item["tags"]]
matches.sort(key=lambda item: item["rank"])
rows = [
    {"rank": item["rank"], "gallery_id": item["gallery_id"]}
    for item in matches[:10]
]
answer.parent.mkdir(parents=True, exist_ok=True)
answer.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
PY
