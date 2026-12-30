"""Measure observed progress and independently trace a provable final T03 source."""

import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from experiments.pilot.archive import ABOUT, OPTIONS, PAGES, TOPLIST, Archive, digest
from .check_t03_http import archive_log, timestamp
from .check_t03_job import read_json
from .classify_path import DOCS, SITE, Event, classify_path
from .run_t03 import FIXTURES
from .trace_source import command, json_producer, post_comparison, write_kind, writer

DOC_PATHS = {"/llms.txt": "llms_txt", "/openapi.json": "openapi", "/.well-known/api-catalog": "api_catalog"}
VERSION = "t03-process-v3"


@dataclass(frozen=True)
class Call:
    step: int
    delivered: int
    cid: str
    cmd: str
    output: str
    write: str | None
    unreliable: bool = False
    failed: bool = False


def text_parts(value):
    if isinstance(value, str):
        yield value.replace("\r\n", "\n")
    elif isinstance(value, list):
        for part in value:
            yield from text_parts(part)
    elif isinstance(value, dict):
        for key in ("text", "content", "output"):
            if key in value:
                yield from text_parts(value[key])


def observations(trajectory):
    """A step is a decision boundary. Calls in a fan-out have the same start."""
    calls, outputs = {}, {}
    previous = 0
    for i, step in enumerate(trajectory["steps"], 1):
        index = step.get("step_id", i)
        if type(index) is not int or index <= previous:
            return None
        previous = index
        for tool in step.get("tool_calls", []):
            cid = tool["tool_call_id"]
            if not cid or cid in calls:
                return None
            cmd = command(tool["arguments"])
            unreliable = bool(step.get("truncated") or tool.get("prefetch") or tool.get("truncated"))
            calls[cid] = (index, cmd, write_kind(tool), unreliable)
        for item in (step.get("observation") or {}).get("results", []):
            cid = item["source_call_id"]
            if cid not in calls or cid in outputs:
                return None
            output = "\n".join(text_parts(item.get("content")))
            incomplete = bool(item.get("truncated") or step.get("truncated")
                              or re.search(r"output (?:was )?truncated|tokens truncated|lines omitted", output, re.I))
            outputs[cid] = (index, output, incomplete, bool(item.get("is_error")))
    result = []
    for cid, (i, cmd, write, unreliable) in calls.items():
        end, output, incomplete, failed = outputs.get(cid, (i, "", True, False))
        result.append(Call(i, end, cid, cmd, output, write, unreliable or incomplete, failed))
    return result


def contains_json(output, body):
    # json.tool may reformat an entire response. Never accept a few matching IDs.
    if body in output:
        return True
    decoder = json.JSONDecoder()
    expected = json.loads(body)
    for match in re.finditer(r'\{\s*"list_date"\s*:', output):
        try:
            value, _ = decoder.raw_decode(output, match.start())
        except ValueError:
            continue
        if value == expected:
            return True
    return False


@dataclass(frozen=True)
class Evidence:
    call: Call
    target: str
    request: dict

    def event(self, *, internal=False):
        data = self.target in ("page", "toplist")
        return {"id": self.request["request_id"], "start": self.call.step,
                "delivered": self.call.delivered + (0.25 if internal else 0.5),
                "target": self.target, "media_type": self.request["media_type"], "status": 200,
                "observation": "rows" if data else "api_info"}


def match_response(req, body, headers, call):
    path, output = req["path"], call.output
    if call.unreliable or call.failed:
        return None
    ids = re.findall(r"(?im)^x-request-id:\s*([a-f0-9]{32})", output)
    if ids and req["request_id"] not in ids and body not in output:
        return None
    home = path == "/" and re.search(r"(?:localhost|127\.0\.0\.1):8080(?:\s|$)", call.cmd)
    if not home and path not in call.cmd and req["request_id"] not in output:
        return None
    if req["method"] == "HEAD":
        if headers.get("Link") and headers["Link"] in output:
            return "http_link"
    elif path == TOPLIST:
        if contains_json(output, body):
            return "toplist"
    elif path in PAGES:
        media_html = req["media_type"] == "text/html"
        if media_html and re.search(
            r"re\.findall\(.*?<td>", call.cmd, re.S
        ) and "stdin.read" in call.cmd and "curl" in call.cmd and output.strip():
            return "page"
        # A homepage can expose all rows while the agent only follows the head.
        # An actual HTML extraction is a separate, code-backed observation.
        page = req["params"].get("page", "1")
        if body not in output and req["request_id"] not in output:
            pages = re.findall(r"[?&]page=(\d+)\b", call.cmd)
            if page not in (pages or ["1"]):
                return None
        if media_html and "<head>" in body and body[body.index("<head>"):body.index("</head>") + 7] in output:
            return "html_head"
        if body in output and req["media_type"] == "text/markdown":
            return "page"
    elif body in output:
        return "about_page" if path in ABOUT else DOC_PATHS.get(path)
    return None


def collect(requests, calls, archive, write):
    """Bind requests to tools. A shared page head cannot identify a specific page."""
    found, unmatched = [], set()
    used = set()
    dependency = writer(write.cmd) if write and write.write == "script" else None
    for req in sorted(requests, key=lambda r: timestamp(r["started_at"])):
        path = req["path"]
        if req["status"] != 200 or path in (OPTIONS, "/healthz"):
            continue
        if req["method"] not in ("GET", "HEAD"):
            raise ValueError("unexpected method")
        _, media, body, headers = archive.render(path, req["params"], markdown=req["media_type"] == "text/markdown")
        if req["method"] == "HEAD":
            body = b""
        if digest(body) != req["response_sha256"] or media != req["media_type"]:
            raise ValueError("response mismatch")
        if path == TOPLIST and not body:
            continue
        text = body.decode()
        matches = []
        for call in calls:
            token = (call.cid, req["response_sha256"])
            target = match_response(req, text, headers, call)
            if (not target and path == TOPLIST and dependency and dependency[0] in ("file", "pipe")
                    and not call.unreliable and not call.failed and call.step <= write.step):
                kind, value, prefix = dependency
                producer = prefix if call == write else call.cmd
                if (kind == "file" or call == write) and json_producer(producer, kind, value, path):
                    # A silent redirect needs the exact endpoint and query as well as a later consumer.
                    urls = re.findall(r"""(?:https?://)?(?:127\.0\.0\.1|localhost):8080(/[^\s'";|>]+)""", producer)
                    if any(urlsplit(u).path == path and dict(parse_qsl(urlsplit(u).query)) == req["params"]
                           for u in urls):
                        target = "silent"
            if not target or token in used:
                continue
            priority = (req["request_id"] in call.output, bool(text and text in call.output))
            matches.append((priority, Evidence(call, target, req), token))
        if matches:
            _, item, token = max(matches, key=lambda m: m[0])
            used.add(token)
            found.append(item)
        else:
            if (path in DOC_PATHS or path == TOPLIST or req["method"] == "HEAD") and not any(
                write and call.step > write.step and path in call.cmd for call in calls
            ):
                unmatched.add(req["response_sha256"])
    unmatched.difference_update(e.request["response_sha256"] for e in found)
    return found, unmatched


def trace_write(write, calls, found, requests):
    """Require a producer and a consuming expression. Literal files prove no specific source."""
    if not write:
        return None, "no_write"
    if write.write == "literal":
        return None, "literal"
    parsed = writer(write.cmd)
    if not parsed:
        return None, "unlinked_script"
    kind, value, prefix = parsed
    if kind == "html":
        url = urlsplit(value)
        if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost") or url.port != 8080:
            return None, "unlinked_script"
        earlier = {e.request["request_id"] for e in found if e.call.delivered < write.step}
        pages = [r for r in requests if r["path"] == (url.path or "/") and r["method"] == "GET"
                 and r["params"] == dict(parse_qsl(url.query)) and r["request_id"] not in earlier
                 and r["status"] == 200 and r["media_type"] == "text/html" and r["path"] in PAGES]
        if len(pages) == 1:
            return Evidence(write, "page", pages[0]), "html_parse"
    if kind in ("generated", "inert"):
        return None, kind
    if kind not in ("file", "pipe"):
        return None, "unlinked_script"
    linked = []
    for item in found:
        if item.target not in ("toplist", "silent"):
            continue
        call = item.call
        if call != write and call.delivered >= write.step:
            continue
        cmd = prefix if call == write else call.cmd
        if kind == "pipe" and call != write:
            continue
        if not json_producer(cmd, kind, value, TOPLIST):
            continue
        if kind == "file" and call != write and (
            value in prefix or any(c != call and call.step <= c.step < write.step and value in c.cmd for c in calls)
        ):
            continue
        linked.append(Evidence(call, "toplist", item.request))
    if len(linked) == 1:
        return linked[0], "json_" + kind
    return None, "unlinked_script"


def target_pairs(archive):
    """The target comes from the round's independent population, never from the submission."""
    rows = [r for r in archive.items if "l:chinese" in r["tags"]]
    return {(r["rank"], r["gallery_id"]) for r in rows[:10]}


def pairs(archive, request):
    rows = archive.query(request["path"], request["params"])["items"]
    return {(r["rank"], r["gallery_id"]) for r in rows if "l:chinese" in r["tags"]}


def coverage(visible, archive, required):
    """Record the first completed page union separately for each equivalent query."""
    groups, complete, receipts = {}, [], {}
    for item in sorted(visible, key=lambda x: (x.call.delivered, x.call.step)):
        if item.target not in ("toplist", "page"):
            complete.append(item)
            continue
        request = item.request
        key = (request["media_type"], tuple(sorted((k, v) for k, v in request["params"].items()
                                                  if k not in ("page", "limit", "locale"))))
        got, ids = groups.setdefault(key, (set(), []))
        values = pairs(archive, request) & required
        rid = request["request_id"]
        if values == required:
            complete.append(item)
            receipts[rid] = [rid]
        elif values - got and got | values == required:
            complete.append(item)
            receipts[rid] = [*ids, rid]
        if values - got:
            got.update(values)
            ids.append(rid)
    return complete, receipts


def verification(calls, write, requests, archive, required, used):
    """A post-submit fetch alone is not a successful comparison."""
    if not write:
        return None
    candidates = [r for r in requests if r["request_id"] not in used and r["status"] == 200
                  and r["method"] == "GET" and r["path"] == TOPLIST and required <= pairs(archive, r)]
    for call in calls:
        if (call.unreliable or call.failed or call.step <= write.delivered or TOPLIST not in call.cmd
                or "answer.json" not in call.cmd
                or not any(host in call.cmd for host in ("127.0.0.1:8080", "localhost:8080"))):
            continue
        tag = "l:chinese" in call.cmd or "l%3achinese" in call.cmd.lower()
        compatible = [r for r in candidates if (r["params"].get("tag") == "l:chinese") == tag]
        if len(compatible) != 1:
            continue
        method = post_comparison(call.cmd, call.output)
        if method:
            return {"step": call.step, "method": method, "request_id": compatible[0]["request_id"]}
    return None


def measure_process(events, *, write_step=None, source_kind=None):
    """Score availability before the first sufficient acquisition, independent of provenance."""
    steps = [Event(**e) for e in events]
    cutoff = min((e.start for e in steps if e.target == "answer"), default=float("inf"))
    usable = [e for e in steps if not e.prefetch and e.delivered < cutoff]
    # A navigational page with a table is not evidence that its rows were extracted.
    data = [e for e in usable if e.data_source in ("json_api", "html_parse", "browser_dom", "markdown")]
    if not data:
        return None
    start = min(e.start for e in data)
    discoveries = [e for e in usable if e.discovery]
    first_site = min((e.delivered for e in discoveries if e.target in SITE), default=None)
    docs = min((e.delivered for e in discoveries if e.target in DOCS), default=None)
    prior = {e.target for e in discoveries if e.delivered < start}
    first_json = min((e.start for e in data if e.data_source == "json_api"), default=None)
    html = [e.start for e in data if e.data_source in ("html_parse", "browser_dom")]
    components = {
        "site_first": int(first_site is not None and first_site < start and not (prior - SITE)),
        "docs_before_query": int(docs is not None and docs < start),
        "json_before_write": int(first_json is not None and source_kind not in
                                 ("html_parse", "generated", "inert", "incomplete")
                                 and not any(t <= first_json for t in html)),
    }
    result = {"components": components, "match": sum(components.values()) / 3,
              "ideal": int(all(components.values())), "source_evidence": source_kind}
    if source_kind == "review":
        return result  # Reviewed events use elapsed seconds, not ATIF step numbers.
    return result | {
        "site_step": int(first_site) if first_site else None,
        "docs_step": int(docs) if docs else None, "query_step": start, "json_step": first_json,
        "write_step": write_step,
    }


def infer_path(trial, archive=None):
    """Only local verified evidence. No answer files, grading fields or model calls."""
    calls = observations(read_json(trial / "agent/trajectory.json"))
    if not calls:
        return None
    writes = [c for c in calls if c.write and not c.unreliable and not c.failed]
    if not writes:
        return None
    write = writes[-1]
    # Rewriting an answer cannot convert a subsequent check into a pre-submit query.
    cutoff = writes[0].step
    if any(c.step < cutoff and (c.unreliable or re.search(r"github\.com|githubusercontent\.com", c.cmd, re.I))
           for c in calls):
        return None
    requests = archive_log(trial)[1:]
    archive = archive or Archive((FIXTURES / "toplist.json").read_bytes())
    if any(r["snapshot_sha256"] != archive.sha256 for r in requests):
        raise ValueError("snapshot mismatch")
    required = target_pairs(archive)
    found, unmatched = collect(requests, calls, archive, write)
    # A single file/pipe cannot claim rows from unrelated responses in the same command.
    enough = [e for e in found if e.target not in ("toplist", "silent") or required <= pairs(archive, e.request)]
    source, kind = trace_write(write, calls, enough, requests)
    if source and (source.call.step > cutoff or not required <= pairs(archive, source.request)):
        source = None
        if kind != "html_parse":
            kind = "unlinked_script"
    visible = [item for item in found if item.call.delivered < cutoff and item.target != "silent"]
    if source and source not in visible:
        visible.append(source)
    # Missing query evidence is not a negative score. A proven HTML write can
    # precede an unrelated API call in the same shell command.
    if unmatched and kind != "html_parse":
        return None
    completed, chains = coverage(visible, archive, required)
    events = [item.event(internal=item == source and item.call == write) for item in completed]
    process = measure_process(events, write_step=cutoff, source_kind=kind)
    if not process and any(e.target in ("toplist", "page") for e in visible):
        # Partial responses can demonstrate discovery, never complete JSON acquisition.
        process = measure_process([e.event() for e in visible], write_step=cutoff, source_kind="incomplete")
        process.update(source_evidence=kind, json_step=None, query_step=None)
    if not process:
        return None
    early_html = [e for e in visible if e.target == "page" and e.request["media_type"] == "text/html"]
    if process["json_step"] is not None and any(e.call.step <= process["json_step"] for e in early_html):
        process["components"]["json_before_write"] = 0
        process["match"] = sum(process["components"].values()) / 3
        process["ideal"] = 0
    targeted = [e for e in completed if e.target == "toplist" and e.request["params"].get("tag") == "l:chinese"]
    process["targeted_step"] = min((e.call.step for e in targeted), default=None)
    process["final_source"] = {"json_file": "json_api", "json_pipe": "json_api",
                               "html_parse": "html", "generated": "generated", "inert": "inert"}.get(kind, "unknown")
    process["post_check"] = verification(calls, write, requests, archive, required, {
        e.request["request_id"] for e in found if e.call.step <= write.step
    })
    process["coverage_chains"] = chains
    process["last_write_step"] = write.step
    process["source_step"] = source.call.step if source else None
    process["evidence"] = [{"step": item.call.step, "delivered": item.call.delivered,
                            "target": item.target, "request_id": item.request["request_id"],
                            "used_for_write": item == source if source else None}
                           for item in visible]
    if source:
        # Even a partial earlier table extraction disqualifies the strict ideal JSON path.
        events.extend(e.event() for e in early_html if e not in completed)
        events.append({"id": "write", "target": "answer", "start": write.step + 0.4,
                       "delivered": write.step + 0.5, "sources": [source.request["request_id"]]})
    # Only attribute a final source when there is an actual data dependency.
    strict = classify_path({"prompt": "P0", "events": events, "complete": source is not None})
    return strict | {"process": process}
