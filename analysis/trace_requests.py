"""Request-level evidence for the path score. No network or transcript execution."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from urllib.parse import urlsplit

from experiments.questions import TOPLIST
from .trace_pages import Page, keys, query, reconstruct
from .trace_shell import Request

DEFAULT_LIMIT = 20
PARAMETERS = {
    "list_date", "period_type", "locale", "view", "page", "limit",
    "tag", "tag_mode", "gallery_type", "rank_from", "rank_to",
}


def integer(value):
    return int(value) if re.fullmatch(r"[0-9]{1,6}", value) else 0


@dataclass
class Access:
    step: int
    delivered: int
    call_id: str
    params: dict
    page: Page | None
    proof: str | None
    issue: str | None
    failed: bool
    url: str
    lookup: bool

    @property
    def date(self):
        return self.params.get("list_date")

    @property
    def targeted(self):
        return bool(self.params.keys() & {"tag", "gallery_type", "rank_from", "rank_to"})

    @property
    def size(self):
        return integer(self.params.get("limit", str(DEFAULT_LIMIT)))

    @property
    def bounded(self):
        return (0 < self.size <= DEFAULT_LIMIT and self.params.get("page", "1") == "1"
                and self.params.get("period_type") == "day")


def invalid_parameter(url, params, output):
    # A comma inside a tag is legal. Only flag an encoded separator between
    # distinct language tags, with multi-value syntax or an empty response.
    if params.keys() - PARAMETERS:
        return "unsupported_parameter"
    if params.get("period_type") != "day" or not params.get("list_date"):
        return "missing_board_parameter"
    if re.search(r'(?i)(?:[?&]tag=)(?:l(?:%3a|:)[^&,]*?)%2cl(?:%3a|:)', url):
        if "tag_mode" in params or re.search(r"""(?i)matched_count['"]?\s*[:=]\s*0\b""", output):
            return "encoded_separator"
    return None


def request_proof(call, req, decoded, page):
    """Return the support for a complete usable page, never credit mere URL text."""
    if (not page or req.failed or call.failed or call.unreliable
            or re.search(r"(?i)\btruncated\]|<persisted-output>", call.output)):
        return None
    if decoded and re.search(r"\b\d+\b", call.output):
        return "decoded"
    params = query(req.url)
    size = integer(params.get("limit", str(DEFAULT_LIMIT)))
    if req.dest and re.search(
        rf"""['"]list_date['"]\s*:\s*['"]{re.escape(page.date)}['"]"""
        rf"""[^{{}}]{{0,1000}}?['"]page['"]\s*:\s*{page.number}\b"""
        rf"""[^{{}}]{{0,160}}?['"]page_size['"]\s*:\s*{size}\b""", call.output):
        return "file_header"
    return None


class Requests:
    """Keep physical calls independent of the coverage observer's URL deduplication."""

    def __init__(self, boards):
        self.boards = boards
        self.items = []
        self.outside = []

    def record(self, call, flow, extra, contested):
        # The two static interpreters may recognize the same Python GET.
        # Retain multiplicity within either interpreter, never add their counts.
        python = Counter(extra.urls) | Counter(flow.urls if flow else ())
        transfers = [(r, ("file", r.dest) in extra.consumed) for r in call.shell.requests]
        transfers.extend((Request(url), ("url", url) in extra.consumed)
                         for url in python.elements())
        for req, decoded in transfers:
            if req.head or req.timing_only or urlsplit(req.url).path != TOPLIST:
                continue
            params = query(req.url)
            if not params:
                continue
            if params.get("list_date") not in self.boards:
                if (not call.failed and not req.failed and params.get("period_type") == "day"
                        and re.fullmatch(r"\d{4}-\d{2}-\d{2}", params.get("list_date", ""))):
                    self.outside.append(call.step)
                continue
            page = reconstruct(req.url, self.boards, extended=True)
            proof = request_proof(call, req, decoded, page)
            if req.dest and contested(req.dest):
                proof = None
            lookup = False
            if page and params.get("rank_from") == params.get("rank_to") and "rank_from" in params:
                # A narrowly rechecked rank must actually expose its identity.
                lookup = any(re.search(rf"\b{rank}\b\D{{1,40}}\b{gid}\b", call.output)
                             for _, rank, gid in page.rows)
            self.items.append(Access(
                call.step, call.delivered, call.cid, params, page, proof,
                invalid_parameter(req.url, params, call.output),
                call.failed or req.failed, req.url, lookup,
            ))

    def confirm(self, fetches):
        sources = {(f.call.cid, f.url): f for f in fetches}
        for hit in self.items:
            if not hit.page:
                continue
            f = sources.get((hit.call_id, hit.url))
            if f and f.conflict:
                hit.proof = None
            elif f and f.rows and f.rows == hit.page.rows:
                # A successful download can survive a later pipeline failure;
                # the coverage observer independently proved the saved bytes.
                hit.proof = "inferred" if f.inferred else "visible"


def page_signature(hit):
    """Match equivalent GETs even when defaults are omitted or keys reordered."""
    params = dict(page="1", limit=str(DEFAULT_LIMIT), view="compact", locale="en",
                  tag_mode="or") | hit.params
    return tuple(sorted(params.items()))


def count_repeats(items, boards, required, probe_step):
    """Assign an avoidable transfer to the request OR the row penalty, never both.

    A full-board identity join can use compact IDs. Else a compact sample
    lacks the fields needed to test the selection predicate. Separate filter,
    locale and view series are alternative checks, not repeated data pages.
    """
    identity_only = {d for d, rows in boards.items() if keys(d, rows) <= required}
    signatures = set()
    series = defaultdict(set)
    repeated = 0
    audit = []
    redundant = 0
    failed = {}
    for hit in items:
        if not hit.page:
            continue
        p, rows = hit.params, hit.page.rows
        family = (hit.date, p.get("tag"), p.get("gallery_type"), p.get("locale", "en"))
        if hit.failed:
            # Distinguish a failed computation *after* acquiring rows from a
            # transport failure which never yielded any sample at all.
            if hit.proof:
                failed[family] = hit
            continue
        if not hit.proof:
            continue
        previous = failed.get(family)
        recovery = (previous is not None and previous.delivered < hit.step
                    and hit.bounded and hit.size < previous.size)
        if previous and previous.delivered < hit.step:
            failed.pop(family)
        sig = page_signature(hit)
        is_probe = hit.step == probe_step
        duplicate = not is_probe and sig in signatures
        if not is_probe:
            signatures.add(sig)
        # Multiple equivalent locale or view checks must not inflate the
        # denominator. Keep their row counts only once per original key.
        usable = hit.date in identity_only or p.get("view") == "full" or "tag" in p
        scope = (hit.date, p.get("tag"), p.get("tag_mode", "or"), p.get("gallery_type"),
                 p.get("locale", "en"), None if hit.date in identity_only else p.get("view", "compact"))
        overlap = 0
        check = hit.lookup and rows <= series[scope] and not duplicate
        if duplicate:
            redundant += 1
        elif usable and not recovery and not check:
            overlap = len(rows & series[scope])
            repeated += overlap
            series[scope].update(rows)
        audit.append(dict(step=hit.step, call=hit.call_id, date=hit.date, page=hit.page.number,
                          proof=hit.proof, rows=len(rows), probe=is_probe, eligible=usable,
                          redundant=duplicate, overlap=overlap, recovery=recovery, check=check))
    unique = set().union(*series.values())
    return dict(redundant=redundant, repeated=repeated, total_rows=len(unique) + repeated, pages=audit)
