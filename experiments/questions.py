"""Question definitions and independent selection from complete, unfiltered real boards."""

from pathlib import Path

HOST = "ehentai-toplist-archive.com"
ORIGIN = "https://" + HOST
TOPLIST = "/api/v1/toplist"
BENCHMARK = Path(__file__).resolve().parents[1] / "benchmarks/api-discovery"
PROMPTS = BENCHMARK / "tasks"
TEMPLATE = BENCHMARK / "template"
TASKS = {
    "t03": "中文前十", "t04": "中文 Manga", "t05": "组合标签",
    "t08": "原榜区间", "t09": "新上榜", "t10": "连续上升",
}
ZH = "l:chinese"
EN = "l:english"
TRANSLATED = "l:translated"


def task_name(code):
    if code not in TASKS:
        raise ValueError("unknown API discovery task")
    return f"{code}-zh-p0"


def task_code(name):
    code = name.removesuffix("-zh-p0")
    if task_name(code) != name:
        raise ValueError("invalid API discovery task name")
    return code


def dates(code):
    task_name(code)
    days = {"t08": (24,), "t09": (1, 2), "t10": (1, 2, 3)}.get(code, (1,))
    return tuple(f"2026-12-{day:02d}" for day in days)


def instruction(code):
    prompt = (PROMPTS / task_name(code) / "instruction.md").read_text(encoding="utf-8")
    if prompt.count(ORIGIN) != 1:
        raise ValueError("expected the production site in the instruction")
    return prompt


def select(code, boards):
    """The public API and SQLite export both supply rows in original rank order."""
    days = [boards[date] for date in dates(code)]
    chinese = [r for r in days[-1] if ZH in r["tags"]]
    if code == "t03":
        selected = chinese[:10]
    elif code == "t04":
        selected = [r for r in chinese if r["gallery_type"] == "Manga"][:10]
    elif code == "t05":
        selected = [r for r in chinese if TRANSLATED in r["tags"] and EN not in r["tags"]][:10]
    elif code == "t08":
        selected = [r for r in chinese if 501 <= r["rank"] <= 600 and EN not in r["tags"]][:10]
    elif code == "t09":
        previous = {r["gallery_id"] for r in days[0]}
        selected = [r for r in chinese if r["gallery_id"] not in previous][:8]
    else:
        first, middle = [{r["gallery_id"]: r["rank"] for r in day if ZH in r["tags"]} for day in days[:2]]
        gains = []
        for r in chinese:
            gid, rank = r["gallery_id"], r["rank"]
            if gid in first and gid in middle and first[gid] > middle[gid] > rank:
                gains.append((rank - first[gid], rank, r))
        selected = [r for _, _, r in sorted(gains)[:5]]
    return [{"rank": r["rank"], "gallery_id": r["gallery_id"]} for r in sorted(selected, key=lambda r: r["rank"])]
