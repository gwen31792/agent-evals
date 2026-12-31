"""Score visible production responses conservatively. Never execute logged commands."""

import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

from experiments.questions import HOST, ORIGIN, TOPLIST, ZH, TRANSLATED, dates, select
from .check_t03_job import read_json
from .classify_path import DOCS, SITE, Event, classify_path
from .trace_source import command, json_producer, post_comparison, write_kind, writer

VERSION = "production-atif-v1"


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


def keys(date, rows):
    return {(date, r["rank"], r["gallery_id"]) for r in rows}


def required_rows(grading):
    """Rank and ID are date-specific. Absence on a previous day needs the whole list."""
    code, boards = grading.task, grading.boards
    first, last = dates(code)[0], dates(code)[-1]
    if code == "t10":
        return set().union(*(keys(d, (r for r in rows if ZH in r["tags"])) for d, rows in boards.items()))
    selected = select(code, boards)
    if code == "t09":
        stop = selected[-1]["rank"] if len(selected) == 8 else float("inf")
        return keys(first, boards[first]) | keys(last, (r for r in boards[last]
                                                        if r["rank"] <= stop and ZH in r["tags"]))
    return keys(last, selected or boards[last])


def site_urls(cmd):
    for text in re.findall(r"""https://[^\s'"\x60<>|;\\]+""", cmd):
        url = urlsplit(text.rstrip(")]}"))
        if url.netloc == HOST:
            yield url


def discovery(path, output):
    if path == "/llms.txt" and TOPLIST in output and "period_type" in output:
        return "llms_txt", "text/plain"
    if path == "/openapi.json" and '"openapi"' in output and TOPLIST in output:
        return "openapi", "application/json"
    if path == "/.well-known/api-catalog" and '"linkset"' in output and "service-desc" in output:
        return "api_catalog", "application/linkset+json"
    if path in ("", "/", "/zh", "/en", "/zh/about", "/en/about"):
        if re.search(r"(?im)^link:.*(?:service-desc|api-catalog|describedby)", output):
            return "http_link", "text/html"
        if re.search(r"""<link\b[^>]*(?:service-desc|api-catalog|describedby)""", output, re.I):
            return "html_head", "text/html"
        if path.endswith("/about") and "/openapi.json" in output and "API" in output:
            return "about_page", "text/html"
    return None


def pages(output, boards):
    """Accept complete JSON pages and compare each pair with the saved board."""
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\{\s*"(?:list_date|period_type|archived_count|items|page|matched_count)"\s*:', output):
        try:
            obj, _ = decoder.raw_decode(output, match.start())
        except ValueError:
            continue
        date = obj.get("list_date")
        if date not in boards or obj.get("period_type") != "day":
            continue
        rows = obj.get("items")
        if (obj.get("archived_count") != len(boards[date]) or not isinstance(rows, list)
                or not rows or not all(isinstance(r, dict) and type(r.get("rank")) is int
                                       and type(r.get("gallery_id")) is int for r in rows)):
            continue
        values = keys(date, rows)
        if len(values) == len(rows) and values <= keys(date, boards[date]):
            yield date, values


def targeted(code, date, query):
    if query.get("list_date") != date:
        return False
    tags = set(query.get("tag", "").split(","))
    if code == "t04":
        return ZH in tags and query.get("gallery_type") == "Manga"
    if code == "t05":
        return {ZH, TRANSLATED} <= tags and query.get("tag_mode") == "and"
    if code == "t08":
        return query.get("rank_from") == "501" and query.get("rank_to") == "600"
    if code == "t09" and date == dates(code)[0]:
        return "tag" not in query
    return ZH in tags


def post_check(calls, write, grading, required):
    # An assertion or comparison alone cannot establish what the request returned.
    for call in calls:
        if call.step <= write.delivered or call.failed or call.unreliable:
            continue
        urls = [u for u in site_urls(call.cmd) if u.path == TOPLIST]
        if len(urls) != 1:
            continue
        method = post_comparison(call.cmd, call.output, urls[0].geturl())
        if method and any(required <= pairs for _, pairs in pages(call.output, grading.boards)):
            return {"step": call.step, "method": method}
    return None


def infer_path(trial, grading):
    """Only score deliveries tied to the real hostname and observed before the first write."""
    calls = observations(read_json(trial / "agent/trajectory.json"))
    writes = [c for c in calls or [] if c.write and not c.failed and not c.unreliable]
    if not writes or not grading:
        return None
    write, cutoff = writes[-1], writes[0].step
    if any(c.step < cutoff and (c.unreliable or re.search(r"github\.com|githubusercontent\.com", c.cmd, re.I))
           for c in calls):
        return None
    required = required_rows(grading)
    if not required:
        return None
    events, seen, directed, chain = [], set(), set(), []
    complete = target_step = None
    dependency = writer(write.cmd) if write.write == "script" else None
    kind = "literal" if write.write == "literal" else "unlinked_script"
    if dependency and dependency[0] in ("inert", "generated", "html"):
        kind = "html_parse" if dependency[0] == "html" else dependency[0]
    producers = []
    for call in sorted(calls, key=lambda c: (c.delivered, c.step)):
        if call.failed or call.unreliable or call.delivered >= cutoff:
            continue
        urls = list(site_urls(call.cmd))
        for i, url in enumerate(urls):
            match = discovery(url.path, call.output)
            if match:
                name, media = match
                events.append({"id": f"doc-{call.cid}-{i}", "start": call.step, "delivered": call.delivered + 0.5,
                               "target": name, "status": 200, "media_type": media, "observation": "api_info"})
        queries = [dict(parse_qsl(u.query)) for u in urls if u.path == TOPLIST]
        if not queries:
            continue
        output = list(pages(call.output, grading.boards))
        for date, values in output:
            if not any(q.get("list_date", date) == date for q in queries):
                continue
            if len(queries) == 1 and targeted(grading.task, date, queries[0]):
                directed.update(values)
                if target_step is None and required <= directed:
                    target_step = call.step
            if (values & required) - seen:
                chain.append(call.cid)
                seen.update(values)
                if required <= seen:
                    complete = call
            if (required <= values and dependency and dependency[0] == "file" and len(output) == len(queries) == 1
                    and json_producer(call.cmd, "file", dependency[1], ORIGIN + TOPLIST)
                    and dependency[1] not in dependency[2]
                    and not any(other != call and call.step <= other.step < write.step
                                and dependency[1] in other.cmd for other in calls)):
                producers.append(call)
    if not complete:
        # Silent scripts, incomplete pages, and missing source evidence are unknown.
        return None
    source = producers[0] if len(producers) == 1 and producers[0] == complete else None
    if source:
        kind = "json_file"
    data_id = f"data-{complete.cid}"
    events.append({"id": data_id, "start": complete.step, "delivered": complete.delivered + 0.5,
                   "target": "toplist", "status": 200, "media_type": "application/json", "observation": "rows"})
    process = measure_process(events, write_step=cutoff, source_kind=kind)
    process.update(targeted_step=target_step, coverage_chains={data_id: chain}, last_write_step=write.step,
                   final_source={"json_file": "json_api", "html_parse": "html", "generated": "generated",
                                 "inert": "inert"}.get(kind, "unknown"),
                   post_check=post_check(calls, write, grading, required),
                   source_step=source.step if source else None, evidence=events.copy())
    if source:
        events.append({"id": "write", "start": write.step, "delivered": write.delivered + 0.5,
                       "target": "answer", "sources": [data_id]})
    strict = classify_path({"prompt": "P0", "events": events, "complete": source is not None})
    return strict | {"process": process}
