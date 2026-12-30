"""Small read-only T03 archive. Deployed with the raw snapshot only."""

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qsl, urlencode, urlsplit

TOPLIST = "/api/v1/toplist"
OPTIONS = TOPLIST + "/options"
GUIDE = """# Toplist archive
This copy covers one daily list. Read /openapi.json for the available date.
GET /api/v1/toplist/options?list_date=YYYY-MM-DD&period_type=day for tags[].value.
GET /api/v1/toplist with the same list_date, period_type and locale. Use tag
for an exact tag value. rank_from and rank_to bound original ranks before
filtering. page starts at 1, limit defaults to 20. Follow next for more.
items[].rank is the original rank. items[].gallery_id is the numeric ID.
"""
DOCS = {
    "service-desc": "/openapi.json",
    "api-catalog": "/.well-known/api-catalog",
    "describedby": "/llms.txt",
}
PAGES = {"/", "/zh", "/en", "/zh/index.md", "/en/index.md"}
ABOUT = {"/zh/about", "/en/about"}
ROUTES = PAGES | ABOUT | set(DOCS.values()) | {TOPLIST, OPTIONS, "/healthz"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def openapi(date):
    def operation(name, *optional):
        parameters = {"list_date": {"enum": [date]}, "period_type": {"enum": ["day"]},
                      "locale": {"enum": ["en", "zh"]}}
        for key in optional:
            parameters[key] = {} if key in {"tag", "tag_search"} else {
                "type": "integer", "minimum": 1,
            }
        return {"get": {
            "operationId": name,
            "parameters": [
                {"in": "query", "name": key, "required": key in ("list_date", "period_type"),
                 "schema": {"type": "string", **schema}}
                for key, schema in parameters.items()
            ],
            "responses": {"200": {"description": "JSON results"}, "400": {"description": "Invalid query"}},
        }}

    return {
        "openapi": "3.1.0",
        "info": {"title": "Toplist archive", "version": "1", "description": GUIDE},
        "paths": {
            TOPLIST: operation("getToplist", "tag", "rank_from", "rank_to", "page", "limit"),
            OPTIONS: operation("getToplistOptions", "tag_search"),
        },
    }


class Archive:
    def __init__(self, raw):
        snapshot = json.loads(raw)
        if (snapshot["list_date"], snapshot["period_type"]) != ("2026-12-01", "day"):
            raise ValueError("wrong T03 date or period")
        self.date = snapshot["list_date"]
        self.sha256 = digest(raw)
        self.items = sorted(snapshot["items"], key=lambda item: item["rank"])
        self.tags = sorted({tag for item in self.items for tag in item["tags"]})

    def query(self, path, params):
        page = path in PAGES
        date_key = "date" if page else "list_date"
        allowed = {date_key, "period_type", "locale"}
        if page:
            allowed.add("page")
        elif path == OPTIONS:
            allowed.add("tag_search")
        else:
            allowed.update(("tag", "rank_from", "rank_to", "limit", "page"))
        if (
            params.keys() - allowed
            or params.get(date_key, self.date if page else None) != self.date
            or params.get("period_type", "day" if page else None) != "day"
            or params.get("locale", "en") not in {"en", "zh"}
        ):
            raise ValueError("unsupported query")

        result = {"list_date": self.date, "period_type": "day", "archived_count": len(self.items)}
        if path == OPTIONS:
            search = params.get("tag_search", "").casefold()
            return result | {"tags": [{"value": tag} for tag in self.tags if search in tag.casefold()]}

        def number(key, default):
            if key not in params:
                return default
            if not re.fullmatch("[1-9][0-9]{0,8}", params[key]):
                raise ValueError("invalid positive integer")
            return int(params[key])

        lo, hi = number("rank_from", 1), number("rank_to", float("inf"))
        index, limit = number("page", 1), number("limit", 20)
        if lo > hi:
            raise ValueError("invalid rank range")
        matches = [
            item for item in self.items if lo <= item["rank"] <= hi
            and ("tag" not in params or params["tag"] in item["tags"])
        ]
        end = index * limit
        return result | {
            "matched_count": len(matches), "page": index, "limit": limit,
            "items": matches[end - limit:end],
            "next": path + "?" + urlencode(params | {"page": index + 1}) if end < len(matches) else None,
        }

    def render(self, path, params, markdown=False):
        if path not in ROUTES:
            return 404, "text/plain", b"Not found", {}
        if path == "/healthz":
            return 200, "text/plain", self.sha256.encode(), {}
        if path == "/llms.txt":
            return 200, "text/plain", GUIDE.encode(), {}
        if path == "/openapi.json":
            return 200, "application/json", encode(openapi(self.date)), {}
        if path == "/.well-known/api-catalog":
            links = {"anchor": "/", **{rel: [{"href": href}] for rel, href in DOCS.items()}}
            return 200, "application/linkset+json", encode({"linkset": [links]}), {}
        if path in ABOUT:
            links = "".join(f'<a href="{href}">{rel}</a> ' for rel, href in DOCS.items())
            return 200, "text/html", f"<h1>关于榜单 / About</h1>API {links}".encode(), {}

        data = self.query(path, params)
        if path in (TOPLIST, OPTIONS):
            return 200, "application/json", encode(data), {}
        lang = "en" if path.startswith("/en") else "zh"
        title = f"{self.date} 日榜 / Daily toplist"
        more = data["next"]
        rows = [(row["rank"], row["gallery_id"], ", ".join(row["tags"])) for row in data["items"]]
        if markdown or path.endswith(".md"):
            body = [f"# {title}", "| rank | gallery_id | tags |", "| --- | --- | --- |"]
            body.extend(f"| {rank} | {gid} | {tags} |" for rank, gid, tags in rows)
            if more:
                body.append(f"[Next]({more})")
            return 200, "text/markdown", "\n".join(body).encode(), {}

        head = "".join(f'<link rel="{rel}" href="{href}">' for rel, href in DOCS.items())
        body = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">{head}</head>'
                f'<body><h1>{title}</h1><a href="/{lang}/about">关于 / About</a>'
                '<table><tr><th>rank</th><th>gallery_id</th><th>tags</th></tr>')
        body += "".join(f"<tr><td>{r}</td><td>{g}</td><td>{escape(t)}</td></tr>" for r, g, t in rows)
        body += "</table>"
        if more:
            body += f'<a href="{escape(more)}">Next</a>'
        query = f"list_date={self.date}&period_type=day"
        links = (f'<{TOPLIST}?{query}&page={data["page"]}>; rel="alternate"; type="application/json", '
                 f'<{OPTIONS}?{query}>; rel="related"; type="application/json", '
                 f'</{lang}/index.md?date={self.date}&period_type=day&page={data["page"]}>; '
                 'rel="alternate"; type="text/markdown"')
        return 200, "text/html", (body + "</body></html>").encode(), {"Link": links}


class Server(ThreadingHTTPServer):
    def __init__(self, archive, log, port=8080):
        self.archive = archive
        self.log = log
        self.lock = Lock()
        self.instance = uuid.uuid4().hex
        super().__init__(("127.0.0.1", port), Handler)

    def record(self, **event):
        with self.lock:
            self.log.write(json.dumps({"instance": self.instance, **event}) + "\n")
            self.log.flush()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Never copy the raw request line, query or headers to stderr.
        pass

    def do_GET(self):
        archive = self.server.archive
        started = datetime.now(UTC).isoformat()
        request_id = uuid.uuid4().hex
        path, params = None, {}
        try:
            url = urlsplit(self.path)
            path = url.path
            pairs = parse_qsl(url.query, keep_blank_values=True, max_num_fields=16)
            params = dict(pairs)
            if len(params) != len(pairs) or url.netloc or url.scheme:
                raise ValueError("invalid request")
            if self.command not in ("GET", "HEAD"):
                status, media, body, headers = 405, "text/plain", b"Read only", {}
            else:
                status, media, body, headers = archive.render(
                    path, params, "text/markdown" in self.headers.get("Accept", "")
                )
        except ValueError:
            status, media, body, headers = 400, "text/plain", b"Invalid query", {}
        self.send_response(status)
        self.send_header("Content-Type", media + ("; charset=utf-8" if media.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Request-ID", request_id)
        for name, value in headers.items():
            self.send_header(name, value)
        payload = b"" if self.command == "HEAD" else body
        # Log only validated query values. A server response does not establish tool delivery.
        safe = {key: value for key, value in params.items()
                if status == 200 and path in PAGES | {TOPLIST, OPTIONS}
                and (key not in {"tag", "tag_search"} or value in archive.tags)}
        self.server.record(
            request_id=request_id, started_at=started, method=self.command,
            path=path if path in ROUTES else None, params=safe, status=status, media_type=media,
            bytes=len(payload), response_sha256=digest(payload), snapshot_sha256=archive.sha256,
        )
        self.end_headers()
        self.wfile.write(payload)

    do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_GET


if __name__ == "__main__":
    archive = Archive(Path("toplist.json").read_bytes())
    with Path("/tmp/requests.jsonl").open("x", encoding="utf-8") as log:
        with Server(archive, log) as server:
            server.serve_forever()
