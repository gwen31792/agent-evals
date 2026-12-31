"""Freeze grading data on the host. The agent always queries the public website directly."""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from .questions import HOST, ORIGIN, TOPLIST, dates, instruction, select, task_name

PAGE_SIZE = 100
API = "public-api"
CROSS_CHECKED = "public-api+sqlite"


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fetch(path):
    """No credentials, redirects, external links, retries or implicit fallback."""
    with closing(HTTPSConnection(HOST, timeout=30)) as connection:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError(f"reference request failed (HTTP {response.status})")
        return json.loads(response.read())


def project(row):
    # Avoid retaining titles, links, uploader names or other unrelated fields.
    rank, gid, tags, category = (row[k] for k in ("rank", "gallery_id", "tags", "gallery_type"))
    if (any(type(v) is not int or v <= 0 for v in (rank, gid))
            or not isinstance(tags, list) or not all(isinstance(t, str) for t in tags)
            or (category is not None and not isinstance(category, str))):
        raise ValueError("invalid full-view gallery data")
    return {"rank": rank, "gallery_id": gid, "tags": sorted(t for t in tags if t.startswith("l:")),
            "gallery_type": (category or "").strip() or None}


def read_board(date):
    """Validate all counts and continuations, constructing requests only to the fixed origin."""
    params = {"list_date": date, "period_type": "day", "locale": "en", "view": "full", "limit": str(PAGE_SIZE)}
    rows = []
    count = None
    while True:
        page = len(rows) // PAGE_SIZE + 1
        params["page"] = str(page)
        data = fetch(TOPLIST + "?" + urlencode(params))
        if not isinstance(data, dict):
            raise ValueError("invalid toplist response")
        if count is None:
            count = data["archived_count"]
            if type(count) is not int or count <= 0:
                raise ValueError(f"missing daily archive for {date}")
        expected = {"list_date": date, "period_type": "day", "archived_count": count, "matched_count": count,
                    "range_count": count, "rank_from": None, "rank_to": None, "page_size": PAGE_SIZE,
                    "page_count": (count + PAGE_SIZE - 1) // PAGE_SIZE, "page": page}
        if (any(data[k] != v or type(data[k]) is not type(v) for k, v in expected.items())
                or not isinstance(data["items"], list) or len(data["items"]) != min(PAGE_SIZE, count - len(rows))):
            raise ValueError(f"partial or changing board for {date}, page {page}")
        rows.extend(project(r) for r in data["items"])
        if len(rows) == count:
            if data["next"] is not None:
                raise ValueError("unexpected extra page")
            return rows
        if not isinstance(data["next"], str):
            raise ValueError("missing next page")
        url = urlsplit(data["next"])
        if (url.scheme != "https" or url.netloc != HOST or url.path != TOPLIST or url.fragment
                or sorted(parse_qsl(url.query, keep_blank_values=True)) != sorted((params | {"page": str(page+1)}).items())):
            raise ValueError("unexpected continuation URL")


def database_boards(path, code):
    """Use an existing read-only SQLite export of the production D1 tables."""
    boards = {}
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        for date in dates(code):
            rows = db.execute(f"""
                SELECT t.rank, t.gallery_id, g.gallery_type, g.tags
                FROM toplist_items_{int(date[:4])} AS t LEFT JOIN galleries AS g ON t.gallery_id = g.gallery_id
                WHERE t.list_date = ? AND t.period_type = 'day' ORDER BY t.rank
            """, (date,))
            boards[date] = [project({"rank": rank, "gallery_id": gid, "gallery_type": category,
                                     "tags": [t.strip() for t in (tags or "").split(",") if t.strip()]})
                            for rank, gid, category, tags in rows]
    return boards


@dataclass(frozen=True)
class Reference:
    task: str
    boards: dict
    fetched_at: str
    source: str = API

    def __post_init__(self):
        if (set(self.boards) != set(dates(self.task)) or self.source not in (API, CROSS_CHECKED)
                or datetime.fromisoformat(self.fetched_at).tzinfo is None):
            raise ValueError("invalid grading reference")
        for date, rows in self.boards.items():
            if (not rows or any(project(r) != r for r in rows)
                    or len({r["gallery_id"] for r in rows}) != len(rows)
                    or any(a["rank"] >= b["rank"] for a, b in zip(rows, rows[1:]))):
                raise ValueError(f"missing, duplicate or unordered board data for {date}")

    @property
    def truth(self):
        return encode(select(self.task, self.boards))

    @property
    def pin(self):
        return {"task": self.task, "origin": ORIGIN, "source": self.source, "fetched_at": self.fetched_at,
                "counts": {date: len(rows) for date, rows in self.boards.items()},
                "sha256": digest(encode(self.boards)), "truth_sha256": digest(self.truth),
                "prompt_sha256": digest(instruction(self.task).encode())}

    def save(self, job):
        with (job / "reference.json").open("xb") as f:
            f.write(encode({"pin": self.pin, "boards": self.boards}))


def task_path(pin):
    return f"private/live/{digest(encode(pin))}/{task_name(pin['task'])}"


def load(job, path):
    file = job / "reference.json"
    if file.is_symlink():
        raise ValueError("unexpected reference symlink")
    data = json.loads(file.read_bytes())
    pin = data["pin"]
    result = Reference(pin["task"], data["boards"], pin["fetched_at"], pin["source"])
    if pin != result.pin or path != task_path(result.pin):
        raise ValueError("production task or reference changed")
    return result


def capture(code, database=None):
    """Called only by an explicit live launch, before any model credentials are loaded."""
    try:
        boards = {d: read_board(d) for d in dates(code)}
        if database is not None:
            independent = database_boards(database, code)
            if independent != boards:
                raise ValueError("D1 export and public site disagree")
            boards = independent
        return Reference(code, boards, datetime.now(UTC).isoformat(), CROSS_CHECKED if database is not None else API)
    except (HTTPException, sqlite3.Error, TypeError, KeyError, OSError, ValueError) as exc:
        raise ValueError(f"cannot establish the production reference: {exc}") from exc
