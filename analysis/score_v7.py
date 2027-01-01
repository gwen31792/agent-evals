"""Single production path score. Only observational inputs belong here."""

import re
from fractions import Fraction

from experiments.questions import TOPLIST
from .classify_path import DOCS, SITE
from .trace_requests import DEFAULT_LIMIT, count_repeats, page_signature

VERSION = "production-atif-v7"


def bounded_batch(batch):
    return (bool(batch) and all(h.bounded for h in batch)
            and len({h.date for h in batch}) == len(batch))


def probe_design(items, cutoff):
    """A preview is a separate, bounded decision before a larger acquisition."""
    active = [h for h in items if (not h.failed or h.proof) and h.step < cutoff]
    if not active:
        return None, "direct"
    start = min(h.step for h in active)
    batch = [h for h in active if h.step == start]
    end = max(h.delivered for h in batch)
    if not bounded_batch(batch) or any(h.issue for h in batch):
        return None, "direct"
    following = [h for h in items if end < h.step <= cutoff and (not h.failed or h.proof)]
    if not following:
        return None, "direct"
    # Continuing the same pagination plan, or simply fetching the identical
    # page twice, is not evidence of a diagnostic probe.
    def series(hit):
        return tuple((k, v) for k, v in page_signature(hit) if k != "page")

    previous = {series(h) for h in batch}
    if all(series(h) in previous for h in following):
        return None, "direct"
    # A filtered selection can itself be the requested data, even with a
    # small limit. An unconstrained first page is a schema/volume check.
    if all("tag" in h.params or "gallery_type" in h.params for h in batch):
        return None, "direct"
    if any(h.targeted or h.size < DEFAULT_LIMIT or h.params.get("view") == "full" for h in batch):
        return start, "targeted"
    return start, "general"


def prior_template(calls, events, start):
    # URLs from the command itself, prose or a rel=service-desc link alone
    # cannot authorize a guessed bulk download.
    prior = {e["start"] for e in events if e["target"] in SITE and e["delivered"] < start}
    for call in calls:
        if call.step not in prior or call.delivered >= start:
            continue
        visible = call.output.partition("</persisted-output>")[0]
        for template in re.findall(re.escape(TOPLIST) + r"""\?[^<>\s'"]+""", visible):
            if "list_date=" in template and "period_type=" in template:
                return True
    return False


def basis(calls, events, items, process, probe):
    start = process["query_step"]
    docs = [e for e in events if e["target"] in DOCS]
    batch = [h for h in items if h.step == start]
    errors = sorted({h.issue for h in batch if h.issue})
    before = any(e["delivered"] < start for e in docs)
    anchored = prior_template(calls, events, start)
    launch = not errors and (before or (anchored and bounded_batch(batch)))
    # Allow recovery after an invalid request. A first query does not become
    # a probe merely because more documentation was read afterwards.
    gate = min([process["write_step"]] + [
        h.step for h in items if h.step != probe and (not h.failed or h.proof) and not h.issue
    ])
    reasons = list(errors)
    if not launch and not errors:
        reasons.append("unsupported_launch")
    supported = any(e["delivered"] < gate for e in docs)
    prior_result = any(h.delivered < gate and h.proof for h in items if h.step == probe)
    adopt = supported or (anchored and prior_result)
    if process.get("late_coverage"):
        # The earlier empty result was committed, not just inspected.
        adopt = False
        reasons.append("premature_empty")
    elif not adopt:
        reasons.append("unsupported_adoption")
    return int(launch), int(adopt), gate, reasons


def calculate(site, launch, adopt, coverage, probe, redundant, repeated, total_rows):
    """0–100, exact through aggregation. A recovery or cross-check is not a retry tax."""
    if None in (site, launch, adopt, coverage):
        return None
    if not all(bit in (0, 1) for bit in (site, launch, adopt, coverage)):
        raise ValueError("invalid observation")
    if not 0 <= repeated <= total_rows or redundant < 0:
        raise ValueError("invalid duplicate counts")
    base = Fraction(2 * site + launch + adopt + 2 * coverage, 6)
    probe_loss = {"direct": 0, "targeted": 0, "general": 5, "unrelated": 10}[probe]
    overlap = Fraction(repeated, total_rows) if total_rows else Fraction()
    return base * (100 - probe_loss - 10 * min(Fraction(redundant, 3), 1) - 5 * overlap)


def evaluate(calls, ledger, fetches, required, process):
    items = sorted(ledger.items, key=lambda h: (h.step, h.url, h.delivered))
    if not items:
        return None
    ledger.confirm(fetches)
    probe, design = probe_design(items, process["write_step"])
    launch, adopt, gate, reasons = basis(calls, process["evidence"], items, process, probe)
    counts = count_repeats(items, ledger.boards, required, probe)
    if ledger.outside and min(ledger.outside) < process["query_step"]:
        probe, design = min(ledger.outside), "unrelated"
    bits = process["components"]
    result = calculate(bits["site_first"], launch, adopt, bits["json_before_write"], design,
                       counts["redundant"], counts["repeated"], counts["total_rows"])
    return dict(version=VERSION, value=float(result), exact=str(result),
                site=bits["site_first"], launch=launch, adopt=adopt, coverage=bits["json_before_write"],
                gate=gate, reasons=reasons, probe_step=probe, probe=design, **counts)


def rounded(value):
    """Two decimal places, round half up using integers, no float tie breaks."""
    if value is None:
        return None
    return int(Fraction(value) * 100 + Fraction(1, 2)) / 100


def mean_score(values):
    values = list(values)
    return sum(values, Fraction()) / len(values) if values and None not in values else None


def summary(rows):
    values = []
    for row in rows:
        assessment = row.get("path_score")
        if not assessment:
            values.append(None)
            continue
        value = Fraction(assessment["exact"])
        if (assessment["version"] != VERSION or not 0 <= value <= 100
                or float(value) != assessment["value"]):
            raise ValueError("invalid or mixed path score")
        values.append(value)
    return dict(value=rounded(mean_score(values)), known=len(values)-values.count(None),
                unknown=values.count(None))
