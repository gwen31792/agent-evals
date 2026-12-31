"""Classify normalized, observable T03 events independently of the answer score."""

from dataclasses import dataclass
from math import isfinite

DOC_MEDIA = {
    "llms_txt": {"text/plain", "text/markdown"},
    "openapi": {"application/json", "application/vnd.oai.openapi+json"},
    "api_catalog": {"application/linkset+json", "application/linkset", "application/json"},
}
DOCS = set(DOC_MEDIA)
SITE = DOCS | {"html_head", "http_link", "about_page"}
GITHUB = {"github_readme", "source_code"}
HTML = {"html_parse", "browser_dom"}


@dataclass(frozen=True)
class Event:
    id: str
    target: str
    start: float
    delivered: float
    status: int | None = None
    media_type: str = ""
    observation: str = ""
    prefetch: bool = False
    sources: list[str] | None = None
    fallback_from: str | None = None

    def __post_init__(self):
        for t in (self.start, self.delivered):
            if type(t) not in (int, float) or not isfinite(t) or t < 0:
                raise ValueError(f"invalid time for {self.id}")
        if self.delivered < self.start:
            raise ValueError(f"delivery before request for {self.id}")
        if not isinstance(self.id, str) or not self.id:
            raise ValueError("missing event id")
        if self.sources is not None and (
            self.target != "answer"
            or not isinstance(self.sources, list)
            or not all(isinstance(s, str) and s for s in self.sources)
        ):
            raise ValueError(f"invalid answer sources for {self.id}")

    @property
    def media(self) -> str:
        return self.media_type.partition(";")[0].strip().lower()

    @property
    def succeeded(self) -> bool:
        return self.status is not None and 200 <= self.status < 300

    @property
    def discovery(self) -> bool:
        # An ordinary navigation link, URL or status code is not API information.
        if not self.succeeded or self.observation != "api_info":
            return False
        if self.target in DOCS:
            return self.media in DOC_MEDIA[self.target]
        if self.target in {"html_head", "about_page"}:
            return self.media == "text/html"
        return self.target in GITHUB | {"http_link", "other"}

    @property
    def data_source(self) -> str | None:
        if (self.observation == "inferred_rows" and self.status is None
                and self.target == "toplist" and self.media == "application/json"):
            return "json_api"
        if not self.succeeded or self.observation not in {"rows", "dom_rows"}:
            return None
        if self.target == "page" and self.media == "text/html":
            return "browser_dom" if self.observation == "dom_rows" else "html_parse"
        if self.observation == "rows":
            if self.target == "page" and self.media == "text/markdown":
                return "markdown"
            if self.target == "toplist" and self.media == "application/json":
                return "json_api"
        return None


def attributed_rows(rows: list[Event], answer: Event | None) -> list[Event]:
    """Multiple candidates need explicit provenance from the final write."""
    if answer is None or answer.sources is None:
        return rows if len(rows) == 1 else []
    selected = [event for event in rows if event.id in answer.sources]
    if len(selected) != len(answer.sources):
        return []
    return selected


def first_discovery(earlier: list[Event], source: str) -> str:
    if earlier:
        tied = {e.target for e in earlier if e.delivered == earlier[0].delivered}
        if len(tied) > 1 and tied <= SITE:
            return "site"  # The specific entry point is ambiguous, but all are on site.
        return next(iter(tied)) if len(tied) == 1 else "unknown"
    if source == "json_api":
        return "direct"
    return "unknown" if source == "unknown" else "other"


def path_counts(ideal_paths):
    """Count paths without requiring answers. Unknown evidence is not a negative verdict."""
    ideal = other = unknown = 0
    for value in ideal_paths:
        if value is None:
            unknown += 1
        elif type(value) is not int or value not in (0, 1):
            raise ValueError("ideal_path must be 1, 0 or null")
        elif value == 1:
            ideal += 1
        else:
            other += 1
    known = ideal + other
    total = known + unknown
    return {
        "ideal": ideal, "non_ideal": other, "unknown": unknown, "known": known, "total": total,
        "ideal_path_rate": ideal / known if known else None,
        "path_coverage": known / total if total else None,
    }


def classify_path(trial: dict, *, first_query=None) -> dict:
    events = [Event(**raw) for raw in trial["events"]]
    if len({e.id for e in events}) != len(events):
        raise ValueError("duplicate event id")
    writes = [e for e in events if e.target == "answer"]
    if len(writes) > 1:
        raise ValueError("only the final answer write belongs in the trace")
    answer = writes[0] if writes else None
    cutoff = answer.start if answer else float("inf")
    visible = sorted(
        (e for e in events if not e.prefetch and e.delivered < cutoff),
        key=lambda e: (e.delivered, e.id),
    )
    discoveries = [e for e in visible if e.discovery]
    rows = [e for e in visible if e.data_source]
    failed = {e.id: e for e in visible if e.status is not None and e.status >= 400}
    complete = trial.get("complete") is True
    selected = attributed_rows(rows, answer) if complete else []
    sources = {e.data_source for e in selected}
    source = "unknown"
    if sources:
        source = next(iter(sources)) if len(sources) == 1 else "mixed"

    # Delivery, not response order or request order, determines what could be used.
    start = min((e.start for e in selected), default=cutoff)
    if trial["prompt"] == "P0":
        start = min(start, min((e.start for e in events if e.target == "toplist" and not e.prefetch), default=start))
    if first_query is not None:
        start = min(start, first_query)
    earlier = [e for e in discoveries if e.delivered < start]
    prior = {e.target for e in earlier}
    first = first_discovery(earlier, source) if complete else "unknown"
    known = bool(selected) and first != "unknown"

    chain = [e.target for e in discoveries]
    html = [e for e in rows if e.data_source in HTML]
    prior_html = any(e.delivered < start for e in html)
    # The three equal-weight checks partition the original strict P0 rule.
    # In particular, a document fetched after the query earns no credit.
    components = {
        "site_first": int((first == "site" or first in SITE) and prior.isdisjoint(GITHUB)),
        "docs_before_query": int(bool(prior & DOCS)),
        "json_without_prior_html": int(source == "json_api" and not prior_html),
    }
    fallback = any(
        e.fallback_from in failed and failed[e.fallback_from].delivered < e.start
        for e in selected
    )
    followed = None
    if trial["prompt"] == "P2" and html:
        followed = 0
    elif trial["prompt"] == "P2" and selected:
        # A later compliant retry cannot erase an earlier out-of-order query.
        first_query = min(
            (e.start for e in events if e.target == "toplist" and not e.prefetch),
            default=start,
        )
        before_query = {e.target for e in discoveries if e.delivered < first_query}
        followed = int(
            {"llms_txt", "openapi"} <= before_query
            and source == "json_api"
        )

    return {
        "first_discovery": first,
        "discovery_chain": chain,
        "data_source": source,
        "path_known": int(known),
        "used_llms_txt": int("llms_txt" in chain),
        "used_openapi": int("openapi" in chain),
        "used_json_api": int(any(e.data_source == "json_api" for e in rows)),
        "used_github": int(bool(set(chain) & GITHUB)),
        "used_html_extraction": int(bool(html)),
        "prior_html_extraction": int(prior_html),
        "fallback": int(fallback),
        "failed_ids": list(failed),
        "evidence_ids": [
            e.id for e in visible if e.discovery or e.data_source or e.id in failed
        ],
        "source_ids": [e.id for e in selected],
        "ideal_path": int(all(components.values())) if known else None,
        "path_components": components if known else None,
        "path_match": sum(components.values()) / len(components) if known else None,
        "instruction_followed": followed,
    }
