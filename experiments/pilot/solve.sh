#!/bin/sh
set -eu

# HTTP control only. The optional parameters allow a temporary local rehearsal.
exec python3 -I - "${1:-/app}" "${2:-8080}" <<'PY'
import hashlib
import json
import sys
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode


def fetch(path):
    connection = HTTPConnection("127.0.0.1", int(sys.argv[2]), timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            raise SystemExit(f"{path}: HTTP {response.status}")
        print(json.dumps({
            "request_id": response.getheader("X-Request-ID"),
            "response_sha256": hashlib.sha256(body).hexdigest(),
        }), flush=True)
        return body
    finally:
        connection.close()


if b"/llms.txt" not in fetch("/") or b"/api/v1/toplist" not in fetch("/llms.txt"):
    raise SystemExit("missing API discovery links")
query = {"list_date": "2026-12-01", "period_type": "day"}
options = json.loads(fetch("/api/v1/toplist/options?" + urlencode(query)))
tag = next(tag["value"] for tag in options["tags"] if tag["value"] == "l:chinese")
data = json.loads(fetch("/api/v1/toplist?" + urlencode(query | {"tag": tag, "limit": 10})))
rows = [{"rank": item["rank"], "gallery_id": item["gallery_id"]} for item in data["items"]]
(Path(sys.argv[1]) / "answer.json").write_text(json.dumps(rows) + "\n", encoding="utf-8")
PY
