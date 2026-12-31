"""Score visible and explicitly inferred production rows. Never execute logged commands."""

import json
import re
import shlex
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from experiments.questions import TOPLIST, ZH, TRANSLATED, dates, select
from experiments.reference import digest
from .check_t03_job import read_json
from .classify_path import DOCS, SITE, Event, classify_path
from .trace_flow import python_flow
from .trace_pages import documents, keys, match_pages, query, reconstruct
from .trace_shell import ANSWER, APP, Request, Shell, path_key
from .trace_source import command, file_effects, writer

VERSION = "production-atif-v5"


@dataclass(frozen=True)
class Call:
    step: int
    delivered: int
    cid: str
    cmd: str
    output: str
    write: str | None
    shell: Shell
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
    calls, outputs, scripts, sizes, reads = {}, {}, {}, {}, {}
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
            args = tool["arguments"]
            cmd = command(args)
            cwd = path_key(args.get("cwd") or args.get("workdir") or APP)
            write = None
            script = None
            name = tool.get("function_name", "").lower()
            path = path_key(args.get("file_path") or args.get("path") or args.get("Path") or args.get("AbsolutePath"), cwd)
            if name in ("read", "read_file", "view_file") and path:
                cmd = ""
                if not any(args.get(k) for k in ("offset", "limit", "line_range", "StartLine", "EndLine")):
                    reads[cid] = path
            if name in ("write", "write_file", "create_file"):
                if isinstance(path, str):
                    cmd = "> " + shlex.quote(path)
                    if path == ANSWER:
                        write = "literal"
                    body = args.get("content", args.get("Content"))
                    if isinstance(body, str):
                        sizes[cid] = (path, len(body))
                    if path.endswith(".py") and isinstance(body, str):
                        script = path, body
            here = re.fullmatch(r"""(?s)\s*cat\s*>\s*([\w./-]+\.py)\s*<<\s*'(\w+)'\s*\n(.*?)\n\2\s*""", cmd)
            if here:
                script = path_key(here[1], cwd), here[3]
                cmd, write = "> " + here[1], None
            if script:
                scripts[cid] = script
            unreliable = bool(step.get("truncated") or tool.get("truncated"))
            env = args.get("env")
            optimized = isinstance(env, dict) and str(env.get("PYTHONOPTIMIZE", "")) not in ("", "0")
            calls[cid] = (index, cmd, write, unreliable, cwd, bool(tool.get("prefetch")), optimized)
        for item in (step.get("observation") or {}).get("results", []):
            cid = item["source_call_id"]
            if cid not in calls or cid in outputs:
                return None
            output = "\n".join(text_parts(item.get("content")))
            incomplete = bool(item.get("truncated") or step.get("truncated")
                              or re.search(r"output (?:was )?truncated|tokens truncated|lines omitted", output, re.I))
            extra = item.get("extra") or {}
            status = item.get("exit_code", extra.get("exit_code"))
            failed = (item.get("is_error") or extra.get("tool_result_is_error") or extra.get("status") in ("error", "failed")
                      or status not in (None, 0, "0")
                      or re.search(r"(?im)^(?:process exited with code|exit code:?)\s*[1-9]\d*\b|"
                                   r"^Traceback \(most recent call last\):|^AssertionError\b|^curl: \(\d+\)|^HTTP/\S+ [45]\d\d|"
                                   r"^\s*(?:http_code|response_code)\s*[:=]\s*(?:[45]\d\d|000)\b", output))
            outputs[cid] = (index, output, incomplete, bool(failed))
    result, saved, known, mutations = [], {}, {}, {}
    for cid, (i, cmd, write, unreliable, cwd, prefetch, optimized) in calls.items():
        if prefetch:
            continue
        end, output, incomplete, failed = outputs.get(cid, (i, "", True, False))
        run = re.fullmatch(r"\s*python(?:3(?:\.\d+)?)?\s+([\w./-]+\.py)\s*", cmd)
        program = saved.get(path_key(run[1], cwd)) if run else None
        if program and program[0] < i:
            cmd = "python3 - <<'REPLAY_SOURCE'\n" + program[1] + "\nREPLAY_SOURCE"
        cmd = shell_literals(cmd)
        if optimized and "python" in cmd:
            # Only the optimization flag is relevant. Never copy arbitrary tool environment values.
            cmd = "PYTHONOPTIMIZE=1 " + cmd
        facts = {p: n for p, (when, n) in known.items() if when < i}
        shell = file_effects(cmd, output, cwd, known_files=facts)
        if cid in reads:
            shell.reads.append(("read", [], reads[cid]))
        if ANSWER in shell.written and not write:
            write = "script"
        overlapping = {p for p in shell.changed if mutations.get(p, -1) >= i}
        for path in shell.changed:
            mutations[path] = max(end, mutations.get(path, -1))
            saved.pop(path, None)
            known.pop(path, None)
        if cid in sizes and not (unreliable or incomplete or failed or overlapping):
            path, size = sizes[cid]
            known[path] = (end, size)
        if cid in scripts and not (unreliable or incomplete or failed or overlapping):
            path, body = scripts[cid]
            saved[path] = (end, body)
        result.append(Call(i, end, cid, cmd, output, write, shell, unreliable or incomplete, failed))
    return result


def measure_process(events, *, write_step=None, source_kind=None, first_query=None):
    """Measure prior discovery at the start of acquisition, independent of completion."""
    steps = [Event(**e) for e in events]
    cutoff = min((e.start for e in steps if e.target == "answer"), default=float("inf"))
    usable = [e for e in steps if not e.prefetch and e.delivered < cutoff]
    # A navigational page with a table is not evidence that its rows were extracted.
    data = [e for e in usable if e.data_source in ("json_api", "html_parse", "browser_dom", "markdown")]
    if not data:
        return None
    start = min(e.start for e in usable if e.target == "toplist" or e.data_source)
    if first_query is not None:
        start = min(start, first_query)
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


def shell_literals(cmd):
    """Expand only leading literal assignments, never substitutions or inherited variables."""
    while match := re.match(r"""^\s*(?:cd\s+/app|set -e|(\w+)=['"]?(https://[^'"\s;`$]+)['"]?)\s*(?:;|&&|\n)\s*""", cmd):
        name, value = match.groups()
        cmd = cmd[match.end():]
        if name and value:
            cmd = re.sub(r"\$(?:" + re.escape(name) + r"\b|\{" + re.escape(name) + r"\})", lambda _: value, cmd)
    return cmd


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


@dataclass(eq=False)
class Fetch:
    call: Call
    url: str
    rows: set = field(default_factory=set)
    delivered: int | None = None
    inferred: bool = False
    conflict: bool = False
    unexplained: bool = False
    prefix: set | None = None

    @property
    def used_rows(self):
        return self.rows if self.prefix is None else self.rows & self.prefix


def verified_submission(trial):
    """Corroborate a silent write without examining correctness or using the answer as rows."""
    app = trial / "artifacts/app"
    answer, receipt = app / "answer.json", app / "answer.sha256"
    if not all(p.is_file() and not p.is_symlink() for p in (answer, receipt)):
        return None
    raw = answer.read_bytes()
    if receipt.read_bytes() == (digest(raw) + "\n").encode("ascii"):
        return raw
    return None


def post_check(calls, write, grading, required):
    """Start a separate evidence window. Never infer missing post-write responses."""
    later = [c for c in calls if c.step > write.delivered]
    for call in later:
        if call.write:
            break
        if call.failed or call.unreliable or "==" not in call.cmd:
            continue
        _, _, sources, _, method = collect(later, grading.boards, call, call.step, "verification")
        if not method or not sources or any(f.conflict or not f.used_rows for f in sources):
            continue
        if required <= set().union(*(f.used_rows for f in sources)):
            return {"step": call.step, "method": method}
    return None


def jq_projection(expr):
    expr = re.sub(r"\s", "", expr)
    expr = expr.replace("rank:.rank", "rank").replace("gallery_id:.gallery_id", "gallery_id")
    expr = expr.replace("{gallery_id,rank}", "{rank,gallery_id}")
    return expr in (".items|map({rank,gallery_id})", "[.items[]|{rank,gallery_id}]", ".items",
                    ".items[]", ".items[]|{rank,gallery_id}", ".items[]|[.rank,.gallery_id]",
                    "[.items[]|[.rank,.gallery_id]]")


def projected_pipe(cmd):
    match = re.search(r"""\|\s*jq\s+(?:-[cM]+\s+)?(['"]?)(.*?)\1\s*$""", cmd)
    return bool(match and jq_projection(match[2]))


def jq_write(cmd):
    """Only row-preserving jq projections, with an explicit answer redirect."""
    match = re.fullmatch(r"""(?s)(?:(curl\s+[^|;]+)\|\s*)?jq\s+(?:-[cM]+\s+)?'([^']+)'"""
                         r"""\s*([^>\s]*)\s*>\s*(?:/app/|\./)?answer\.json\s*""", cmd.strip())
    if not match:
        return None
    pipe, expr, path = match.groups()
    if not jq_projection(expr):
        return None
    if pipe and not path:
        return ("pipe", "")
    if path and not pipe:
        return ("file", path)
    return None


def read_sources(deps, files, inline, requests, call, limits, boards):
    """A final write may reuse an earlier file, but never an intervening replacement."""
    linked = []
    for kind, name in sorted(deps):
        if kind == "file":
            path = path_key(name, call.shell.cwd)
            f = inline.get(path, files.get(path))
            if f is None or (path not in inline and f.call.delivered >= call.step):
                return []
        elif kind == "url":
            f = requests.get(name)
        else:
            f = next(iter(requests.values())) if len(requests) == 1 and "|" in call.cmd else None
        if f is None:
            return []
        prefix = None
        limit = limits.get((kind, name))
        if limit is not None:
            page = reconstruct(f.url, boards)
            if page is None:
                return []
            # One original-rank ordered response has a known prefix. Keep the
            # full visible page for process scoring but restrict the write's inputs.
            prefix = set(sorted(page.rows)[:limit])
        linked.append((f, prefix))
    return linked


def capture_rows(call, requests, boards, *, projected):
    hits, conflicts = match_pages(call.output, requests, boards, projected=projected)
    for url in conflicts:
        requests[url].conflict = True
    for url, _, values in hits:
        f = requests[url]
        if values - f.rows:
            f.rows.update(values)
            f.delivered = call.delivered
    if not hits and re.search(r'"(?:list_date|items|gallery_id)"\s*:', call.output):
        for f in requests.values():
            f.unexplained = True


def reconstruct_sources(trial, sources, write, boards):
    """Infer only the missing inputs, after binding visible responses page by page."""
    raw = verified_submission(trial)
    if raw is None:
        return
    for f in sources:
        if f.rows or f.conflict:
            continue
        if f.unexplained:
            # A final answer echo isn't a response, and a different payload is ambiguous.
            try:
                if f.call != write or list(documents(f.call.output)) != [json.loads(raw)]:
                    continue
            except (ValueError, RecursionError):
                continue
        page = reconstruct(f.url, boards)
        if page:
            f.rows = page.rows if f.prefix is None else page.rows & f.prefix
            f.delivered, f.inferred = f.call.delivered, True


def collect(calls, boards, write, cutoff, kind):
    """Bind responses through the first write, or through a separate post-write comparison."""
    events, fetches, files, staged = [], [], {}, {}
    # Index mutations before processing readers. ATIF's list order cannot
    # disambiguate a competing producer, even if that producer is listed last.
    mutations = {}
    for c in calls:
        for path in c.shell.changed:
            mutations.setdefault(path, []).append(c)
    sources = []
    first_query = None
    method = None
    single_writer = sum(c.step == cutoff and bool(c.write) for c in calls) == 1
    for call in calls:
        if call.step > (write.step if write else cutoff):
            break
        final = call == write
        before = call.step < cutoff and call.delivered < cutoff
        verifying = final and kind == "verification"
        inline = verifying or (single_writer and write is not None and call.step == cutoff
                               and call.write == "script" and not call.failed)
        shell = call.shell

        def contested(path):
            return any(c is not call and c.step <= call.delivered and c.delivered >= call.step
                       for c in mutations.get(path, ()))

        available = {p: f for p, f in files.items() if not contested(p)}
        moved = {dst: available[src] for dst, src in shell.moves.items()
                 if src in available and available[src].call.delivered < call.step and not contested(dst)}
        promoted = {dst: staged[src][1] for dst, src in shell.moves.items()
                    if src in staged and staged[src][0].delivered < call.step
                    and not contested(src) and not contested(dst)}
        for path in shell.changed:
            files.pop(path, None)
            available.pop(path, None)
            staged.pop(path, None)
        if before and not call.failed and not call.unreliable:
            files.update(moved)
            staged.update({dst: (call, inputs) for dst, inputs in promoted.items()})

        def file_rows(path):
            """Bound a filter's inputs without granting credit for an unverified request."""
            prior = available.get(path)
            if prior and prior.call.delivered < call.step and not prior.conflict:
                if prior.rows:
                    return prior.used_rows, prior.url
                url = prior.url
            else:
                urls = [r.url for r in shell.requests if r.dest == path and not r.failed and not r.head]
                if len(urls) != 1:
                    return None
                url, = urls
            page = reconstruct(url, boards)
            return (page.rows, url) if page else None

        # Only an actual HTTP operand or a resolved Python request can start a query.
        flow = (python_flow(call.cmd, boards, shell.cwd, file_rows=file_rows,
                            check_output=call.output if verifying else None)
                if shell.run_python and "python" in call.cmd else None)
        if verifying and flow:
            method = flow.comparison
        transfers = list(shell.requests)
        if flow:
            transfers.extend(Request(url, stdout=("url", url) in flow.printed) for url in flow.urls)
        requests, emitting, produced = {}, {}, {}
        for i, req in enumerate(transfers):
            url = urlsplit(req.url)
            if url.path != TOPLIST:
                if before and req.stdout and not call.failed and not call.unreliable and not req.failed:
                    match = discovery(url.path, call.output)
                    if match and (not req.head or match[0] == "http_link"):
                        name, media = match
                        events.append({"id": f"doc-{call.cid}-{i}", "start": call.step,
                                       "delivered": call.delivered + 0.5, "target": name,
                                       "status": 200, "media_type": media, "observation": "api_info"})
                continue
            params = query(req.url)
            if req.head or (params and "list_date" in params and params["list_date"] not in boards):
                continue
            if req.timing_only:
                hits, conflicts = match_pages(call.output, [req.url], boards)
                if not hits or conflicts or call.failed or call.unreliable:
                    continue
            if first_query is None and (call.step < cutoff or inline):
                first_query = call.step
            # A truncated query still happened. Its payload cannot supply rows,
            # a file producer or a receipt-backed inference, even on a later read.
            if (params is None or req.timing_only or call.failed or call.unreliable
                    or req.failed or not (before or inline)):
                continue
            f = requests.setdefault(req.url, Fetch(call, req.url))
            if req.stdout:
                emitting[f.url] = f
            if req.dest and not contested(req.dest):
                produced[req.dest] = f

        if before and not call.failed and not call.unreliable:
            reads = [path for name, args, path in shell.reads
                     if name == "read" or (name == "cat" and len(args) == 1)
                     or (name == "jq" and len(args) >= 2 and jq_projection(args[-2]))]
            if flow:
                reads.extend(path for src, path in flow.printed if src == "file")
            if len(reads) == 1 and not emitting:
                f = available.get(reads[0])
                if f and f.call.delivered < call.step:
                    capture_rows(call, {f.url: f}, boards, projected=True)

        # Resolve a temporary result against the versions it read when it was
        # created, not whatever happens to occupy the same paths at promotion.
        if before and flow and not call.failed and not call.unreliable:
            for path, (deps, limits) in flow.staged.items():
                if not contested(path):
                    staged[path] = (call, read_sources(deps, available, produced, requests, call, limits, boards))
        linked = []
        if (final and kind == "unlinked_script") or inline:
            jq = jq_write(call.cmd)
            deps = flow.sources if flow else ([jq] if jq else [])
            bindings = read_sources(deps, available, produced, requests, call, flow.limits if flow else {}, boards)
            if not deps and not verifying and final:
                bindings = promoted.get(ANSWER, [])
            linked = [f for f, _ in bindings]
            if final and (kind == "unlinked_script" or verifying):
                for f, prefix in bindings:
                    f.prefix = prefix
                sources = linked
        if inline:
            # Only data linked to this write establishes intra-command ordering.
            requests = {url: f for url, f in requests.items() if f in linked}
            emitting = {url: f for url, f in emitting.items() if url in requests}
        if emitting:
            projected = before and bool(projected_pipe(call.cmd) or flow and flow.printed)
            capture_rows(call, emitting, boards, projected=projected)
        fetches.extend(requests.values())
        if before:
            files.update(produced)
    return events, fetches, sources, first_query, method


def infer_path(trial, grading):
    """Score verified deliveries and bounded, receipt-backed dataflow, never command text alone."""
    calls = observations(read_json(trial / "agent/trajectory.json"))
    writes = [c for c in calls or [] if c.write and not c.failed and not c.unreliable]
    if not writes or not grading:
        return None
    # ATIF has no completion order within a decision step. A later write
    # supersedes earlier ones only after their results have been delivered.
    last_step = max(c.step for c in writes)
    possible = [c for c in writes if c.delivered >= last_step]
    failed_tail = any(c.write and c.failed and c.delivered >= last_step for c in calls)
    write = possible[0] if len(possible) == 1 and not failed_tail else None
    # A command can fail after creating a draft (for example, a later assertion).
    cutoff = min(c.step for c in calls if c.write)
    if any((c.step <= cutoff and re.search(r"github\.com|githubusercontent\.com", c.cmd, re.I))
           or (c.write and c.unreliable and c.delivered >= last_step) for c in calls):
        return None
    required = required_rows(grading)
    if not required:
        return None
    kind = "failed_write" if failed_tail else "ambiguous_write"
    if write:
        kind = "literal" if write.write == "literal" else "unlinked_script"
    dependency = writer(write.cmd) if write and write.write == "script" else None
    if dependency and dependency[0] in ("inert", "generated", "html"):
        kind = "html_parse" if dependency[0] == "html" else dependency[0]
    events, fetches, sources, first_query, _ = collect(calls, grading.boards, write, cutoff, kind)
    if sources and any(not f.rows for f in sources):
        reconstruct_sources(trial, sources, write, grading.boards)

    observed, seen, directed = set(), set(), set()
    chain, selected, data_events, page_evidence = [], [], [], []
    complete = completed_by = target_step = None
    available = (x for x in fetches if x.rows and not x.conflict)
    for i, f in enumerate(sorted(available, key=lambda x: (x.delivered, x.call.step))):
        eid = f"data-{f.call.cid}-{i}"
        date = next(iter(f.rows))[0]
        params = query(f.url)
        if not f.inferred:
            observed.update(f.rows)
        if targeted(grading.task, date, params):
            directed.update(f.rows)
            if target_step is None and required <= directed:
                target_step = f.delivered
        contributes = bool((required & f.rows) - seen)
        if contributes:
            if f.call.cid not in chain:
                chain.append(f.call.cid)
            seen.update(f.rows)
            if required <= seen:
                complete = f.delivered
                completed_by = eid
        if not contributes and f not in sources:
            continue
        page_evidence.append({"id": eid, "call_id": f.call.cid, "date": date, "page": params.get("page", "1"),
                              "rows": len(f.rows), "required": len(required & f.rows), "inferred": f.inferred})
        data_events.append({"id": eid, "start": f.call.step, "delivered": f.delivered + 0.5,
                            "target": "toplist", "status": None if f.inferred else 200,
                            "media_type": "application/json", "observation": "inferred_rows" if f.inferred else "rows"})
        if f in sources:
            selected.append(eid)
    if complete is None:
        return None
    linked = (sources and all(f.used_rows and not f.conflict for f in sources)
              and required <= set().union(*(f.used_rows for f in sources)))
    if linked:
        kind = "json_script" if any(f.call == write for f in sources) else "json_file"
    else:
        selected = []
    events.extend(data_events)
    process = measure_process(events, write_step=cutoff, source_kind=kind, first_query=first_query)
    source_steps = sorted({f.call.step for f in sources}) if linked else []
    process.update(json_step=complete, targeted_step=target_step, coverage_chains={completed_by: chain},
                   last_write_step=max(c.step for c in calls if c.write), observed_rows=len(required & observed),
                   inferred_rows=len(required - observed), required_rows=len(required),
                   pages=page_evidence, source_ids=selected, source_inferred=bool(linked and any(f.inferred for f in sources)),
                   final_source={"json_file": "json_api", "json_script": "json_api", "html_parse": "html",
                                 "generated": "generated", "inert": "inert"}.get(kind, "unknown"),
                   post_check=post_check(calls, write, grading, required) if write else None,
                   source_steps=source_steps, source_step=source_steps[0] if source_steps else None,
                   evidence=events.copy())
    if linked:
        # Within a proven read -> write script, the response precedes the write.
        events.append({"id": "write", "start": write.delivered + 0.75, "delivered": write.delivered + 1,
                       "target": "answer", "sources": selected})
    strict = classify_path({"prompt": "P0", "events": events, "complete": bool(linked)}, first_query=first_query)
    return strict | {"process": process}
