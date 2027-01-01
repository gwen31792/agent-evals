"""Match tool deliveries to requests without using the answer to supply rows."""

import datetime
import re
from urllib.parse import urlsplit

from .trace_pages import query, reconstruct
from .trace_shell import path_key

# Rows in an explicit JSON/Python mapping, tuple, delimited table or labelled
# Python print. A match is only a candidate until bound to an actual projection.
_MAPPING = re.compile(
    r"""["']?rank["']?\s*[:=]\s*(\d{1,7})[\s,]+["']?(?:gallery_id|gid)["']?\s*[:=]\s*(\d{1,18})\b"""
)
_COLUMNS = re.compile(r"(?m)(?:^[ \t]*|\(|\[)(\d{1,7})[,\t |]+(\d{1,18})(?=\s|[,\])]|$)")


def pairs(text):
    return {(int(a), int(b)) for pattern in (_MAPPING, _COLUMNS) for a, b in pattern.findall(text)}


def doc_delivery(call, request, same):
    """Saved document bytes count at read time, unlike their URL or file size."""
    broken_pipe = (
        "curl: (23)" in call.output
        and re.search(r"\|\s*head\b", call.cmd)
        and re.search(r"(?im)^(?:HTTP/\S+ 2\d\d\b|<!DOCTYPE html>)", call.output)
    )
    if (call.failed and not broken_pipe) or (call.unreliable and not call.preview) or request.failed:
        return False
    if request.stdout or request.document_body:
        return True
    if request.dest:
        tail = re.search(r"(?:^|[;&])\s*cat\s+([\w./-]+)\s*$", call.cmd)
        if request.dest in same or (tail and path_key(tail[1], call.shell.cwd) == request.dest):
            return True
    if (
        not request.dest
        and urlsplit(request.url).path == "/llms.txt"
        and re.search(r"(?m)^# [^\n]+", call.output)
        and "list_date" in call.output
        and re.search(r"\bcurl\b[^;\n|]*?/llms\.txt(?:[\s;]|$)", call.cmd)
    ):
        return True
    if urlsplit(request.url).path in ("", "/", "/en", "/zh", "/about", "/en/about", "/zh/about"):
        if call.shell.header_files & same or (
            re.search(r"(?im)^link:", call.output)
            and any(
                re.search(r"\b(?:head|cat)\s+[^;&|\n]*" + re.escape(h) + r"(?:\s|$)", call.cmd)
                for h in call.shell.header_files
                if h
            )
        ):
            return True
        if re.search(r"(?:^|\s)(?:-D|--dump-header)(?:\s+|=)-\s", call.cmd):
            return True
    if not request.dest and not request.head and re.search(r"\|\s*head\s+-c\s+\d+", call.cmd):
        # Reading a prefix is useful when the API signature itself was delivered.
        return not re.search(r"\|\s*head\s+-c\s+\d+[ \t]+[^;&|\s]", call.cmd)
    return False


def page_for(url, boards):
    return reconstruct(url, boards, extended=True)


def resolve_origins(refs, by_file, requests, shell):
    """Return the exact contributing fetches, or none if a source is unbound."""
    result = []
    for kind, path in sorted(refs):
        if kind == "file":
            candidates = by_file.get(path)
        elif kind == "url":
            candidates = [requests.get(path)]
        elif kind == "pipe":
            piped = [r for r in shell.requests if r.dest is None and query(r.url)]
            candidates = [requests.get(piped[0].url)] if len(piped) == 1 else []
        else:
            return []
        if not candidates or any(f is None or f.conflict for f in candidates):
            return []
        result.extend(candidates)
    return list(dict.fromkeys(result))


def counted_series(text, pages, days):
    """Multi-page inference requires a whole contiguous series *and* corroboration."""
    if not pages or any(p is None for p in pages):
        return False
    day = pages[0].date
    if len({p.date for p in pages}) != 1 or {p.number for p in pages} != set(range(1, pages[0].count + 1)):
        return False
    distinct = set().union(*(p.rows for p in pages))
    size = len(distinct)
    if sum(len(p.rows) for p in pages) != size:
        return False
    # A count of the whole archive alone does not prove a filtered result.
    # Do not let one day's confirmation stand in for several days.
    lines = set(text.splitlines())
    date = datetime.date.fromisoformat(day)
    aliases = rf"(?i)\b(?:{re.escape(date.strftime('%b'))}\s+|day\s*|d)0?{date.day}\b"
    dated = {line for line in lines if day in line or re.search(aliases, line)}
    if (
        len(days) == 1
        and str(size) in lines
        and all(any(f"page={page.number}" in line and day in line for line in dated) for page in pages)
    ):
        return True
    if dated:
        lines = dated
    pattern = re.compile(
        rf"(?i)(?:\b{size} (?:entries|unique|items)\b|"
        rf"\b(?:fetched|total|matches|items|entries|count|ids|n)\b[^\n\d]{{0,18}}{size}\b|"
        rf"(?:->|l:[\w-]+:)\s*{size}\b|"
        rf"^(?:{re.escape(day)}|\s*\d+)\s+{size}\s+{size}\b|"
        rf"^{re.escape(day)}.*\}}\s+{size}\s*$)"
    )
    matches = {line for line in lines if pattern.search(line)}
    if not matches:
        return False
    if dated or len(days) == 1:
        return True
    return len(matches) >= len(days) and not any(re.search(r"\d{4}-\d\d-\d\d", line) for line in matches)


def coverage(call, fetches, boards, *, allow_inference, projection, counted, receipt):
    """Accumulate confirmed rows per fetch, retaining the actual acquisition time."""
    if not fetches or call.failed or call.unreliable:
        return
    text = call.output
    candidates = pairs(text) if projection else set()
    if not candidates and not (receipt and allow_inference and counted):
        return
    series = {}
    for f in fetches:
        if f.conflict or f.call.unreliable or f.call.failed:
            continue
        params = query(f.url)
        pg = page_for(f.url, boards)
        if not pg:
            continue
        index = tuple(sorted((k, v) for k, v in params.items() if k != "page"))
        series.setdefault(index, []).append((f, pg))
    days = {p.date for group in series.values() for _, p in group}
    for entries in series.values():
        day = entries[0][1].date
        linked = set(f for f, _ in entries)
        visible = set()
        possible = {(day, rank, gid) for rank, gid in candidates}
        requested = set().union(*(p.rows for _, p in entries))
        if len(days) == 1 and (len(series) == 1 or requested == possible):
            visible = possible
        full = (
            receipt
            and allow_inference
            and linked <= counted
            and counted_series(text, [p for f, p in entries], days)
        )
        if len(fetches) == 1 and not projection and not call.write and not next(iter(fetches)).call.shell.changed:
            full = False  # A disposable count/sample is not a demonstrated row consumer.
        for f, page in entries:
            if f.rows or f.unexplained:
                continue
            confirmed = visible & page.rows
            if confirmed and f in projection:
                f.rows = confirmed
                f.delivered = f.call.delivered
                f.confirmed = call.delivered
            if (
                not full
                and receipt
                and allow_inference
                and f.call is not call
                and not f.rows
                and page.count == 1
                and f in counted
                and re.search(
                    rf"(?m)^{re.escape(day)}[^\n]{{0,95}}\bitems[ :=]+{len(page.rows)}\b"
                    rf"[^\n]{{0,80}}page_count[ :=]+1\b",
                    f.call.output,
                )
            ):
                # Per-file metadata from the producer, with a later actual read.
                f.rows = page.rows
                f.inferred = True
                f.delivered = f.call.delivered
                f.confirmed = call.delivered
            if full and not f.rows:
                f.rows = page.rows
                f.inferred = True
                f.delivered = f.call.delivered
                f.confirmed = call.delivered


def validate_pages(call, linked, evidence, by_file, requests, boards):
    """A checked rank span can attest a group of pages, not each one's read time."""
    for refs, constraint in evidence.validated:
        group = resolve_origins(refs, by_file, requests, call.shell)
        if not group or not all(f in linked and not f.unexplained for f in group):
            continue
        pages = [page_for(f.url, boards) for f in group]
        if any(p is None for p in pages) or len({p.date for p in pages}) != 1:
            continue
        rows = set().union(*(p.rows for p in pages))
        if len(rows) != sum(len(p.rows) for p in pages):
            continue
        if constraint == "archive":
            if len(rows) != len(boards[pages[0].date]):
                continue
        elif sorted(rank for _, rank, _ in rows) != list(constraint):
            continue
        moment = max(f.call.delivered for f in group)
        for f, p in zip(group, pages):
            if not f.rows:
                f.rows = p.rows
                f.delivered = moment
                f.confirmed = call.delivered
                f.inferred = True


def standalone_tail(call, req, boards):
    """A clipped multi-response tool can retain a separate complete final table."""
    if not call.preview or call.failed or req.failed or len(call.shell.requests) < 2:
        return set()
    tail = call.output.splitlines()
    page = page_for(req.url, boards)
    if (
        not page
        or not re.search(r"\|\s*python", call.cmd)
        or not tail
        or "gallery_id" not in call.cmd
        or "rank" not in call.cmd
    ):
        return set()
    n = len(page.rows)
    # Require the entire contiguous table, including its own leading count.
    lines = [line for line in tail if line.strip()]
    if len(lines) <= n or not re.search(rf"(?i)^total\b.*?\b{n}\b", lines[-n - 1]):
        return set()
    rows = [re.match(r"^\s*(\d+)\s+(\d+)\b", line) for line in lines[-n:]]
    if not all(rows):
        return set()
    values = {(page.date, int(m[1]), int(m[2])) for m in rows}
    return values if values == page.rows else set()


def confirmed_empty(call, evidence):
    """Positive evidence of an executed empty draft, not lack of recognised data."""
    return bool(
        call.write
        and not call.failed
        and not call.unreliable
        and evidence.writes == 1
        and evidence.written
        and evidence.written <= evidence.empty
        and evidence.consumed == evidence.empty
        and re.search(r"(?mi)^\s*(?:answer|result)?\s*[:=]?\s*\[\s*\]\s*$", call.output)
    )
