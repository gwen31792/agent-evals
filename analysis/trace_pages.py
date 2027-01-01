"""Bind visible JSON to a public daily request. No requests are made during replay."""

import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit

from experiments.questions import HOST, ORIGIN, TOPLIST


def keys(date, rows):
    return {(date, r["rank"], r["gallery_id"]) for r in rows}


def query(url):
    parsed = urlsplit(url)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    if (parsed.scheme == "https" and parsed.netloc == HOST and parsed.path == TOPLIST
            and not parsed.fragment and len(pairs) == len(dict(pairs))):
        return dict(pairs)
    return None


@dataclass(frozen=True)
class Page:
    date: str
    rows: set
    number: int
    count: int
    next_url: str | None


def reconstruct(url, boards, *, extended=False):
    """Only reconstruct fully specified queries on fields preserved by Reference.project."""
    params = query(url)
    if not params or params.keys() - {"list_date", "period_type", "locale", "view", "limit", "page",
                                      "rank_from", "rank_to", "gallery_type", "tag", "tag_mode"}:
        return None
    date = params.get("list_date")
    if (
        date not in boards
        or params.get("period_type") != "day"
        or not (
            params.get("locale", "en") == "en"
            or extended
            and params.get("locale") == "zh"
            and "tag" not in params
        )
        or params.get("view", "compact") not in ("full", "compact")
        or params.get("tag_mode", "or") not in ("or", "and")
        or ("rank_from" in params) != ("rank_to" in params)
    ):
        return None
    try:
        limit, page = int(params.get("limit", 20) if extended else params["limit"]), int(params.get("page", "1"))
        low, high = int(params.get("rank_from", 1)), int(params.get("rank_to", 1000))
    except (ValueError, KeyError):
        return None
    if not (1 <= limit <= (1000 if extended else 100) and 1 <= page <= 1000 and 1 <= low <= high <= 1000):
        return None
    # A percent-encoded comma belongs to the tag itself, not to the array separator.
    if re.search(r"(?:^|[?&])(?:tag|gallery_type)=[^&]*%2c", url, re.I):
        return None
    tags = set(params["tag"].split(",")) if "tag" in params else set()
    categories = set(params["gallery_type"].split(",")) if "gallery_type" in params else set()
    if any(not tag.startswith("l:") for tag in tags):
        return None
    test = all if params.get("tag_mode") == "and" else any
    matches = [r for r in boards[date] if low <= r["rank"] <= high
               and (not categories or r["gallery_type"] in categories)
               and (not tags or test(t in r["tags"] for t in tags))]
    count = (len(matches) + limit - 1) // limit
    if page > count:
        return None
    following = None
    if page < count:
        following = ORIGIN + TOPLIST + "?" + urlencode(params | {"page": page + 1}, safe=",")
    return Page(date, keys(date, matches[(page-1)*limit:page*limit]), page, count, following)


def documents(text):
    """Read outer JSON values, including JSON lines and tool wrappers, in linear scans."""
    decoder = json.JSONDecoder()
    start = 0
    for i, match in enumerate(re.finditer(r"[\[{]", text)):
        if match.start() < start:
            continue
        if i > 50000:
            return
        try:
            obj, start = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        if isinstance(obj, list) and obj and all(isinstance(item, dict) and "items" in item for item in obj):
            yield from obj
        else:
            yield obj


def _pairs(rows, date):
    values = set()
    for item in rows:
        if isinstance(item, dict):
            rank, gid = item.get("rank"), item.get("gallery_id")
        elif isinstance(item, list) and len(item) == 2:
            rank, gid = item
        else:
            return None
        if type(rank) is not int or type(gid) is not int:
            return None
        values.add((date, rank, gid))
    return values if values and len(values) == len(rows) else None


def match_pages(text, urls, boards, *, projected=False):
    """Bind each visible page to one request. Do not treat another page's output as a conflict."""
    requests = {url: q for url in urls if (q := query(url)) is not None}
    hits, conflicts, bare = [], set(), []
    if not requests:
        return hits, conflicts
    bounds = {url: reconstruct(url, boards) for url in requests}
    for data in documents(text):
        if isinstance(data, dict) and ("items" in data or "list_date" in data):
            date = data.get("list_date")
            candidates = [url for url, params in requests.items()
                          if params.get("list_date", date) == date
                          and ("page" not in data or str(data["page"]) == params.get("page", "1"))]
            if (not isinstance(date, str) or date not in boards or data.get("period_type") != "day"
                    or type(data.get("archived_count")) is not int or data["archived_count"] != len(boards[date])
                    or not isinstance(data.get("items"), list)):
                conflicts.update(candidates or requests)
                continue
            values = _pairs(data["items"], date)
            if not values or not values <= keys(date, boards[date]):
                conflicts.update(candidates or requests)
                continue
            matches = [url for url in candidates
                       if requests[url].get("period_type", "day") == "day"
                       and (bounds[url] is None or values <= bounds[url].rows)]
            if len(matches) != 1:
                conflicts.update(candidates or requests)
                continue
            hits.append((matches[0], date, values))
        elif projected and len(requests) == 1:
            if isinstance(data, list) and data and isinstance(data[0], (dict, list)):
                bare.extend(data)
            elif isinstance(data, list) or isinstance(data, dict) and "rank" in data:
                bare.append(data)
    if bare:
        (url, params), = requests.items()
        date = params.get("list_date")
        if date in boards and params.get("period_type") == "day":
            values = _pairs(bare, date)
            page = bounds[url]
            if values and values <= (page.rows if page else keys(date, boards[date])):
                hits.append((url, date, values))
            else:
                conflicts.add(url)
    return hits, conflicts
