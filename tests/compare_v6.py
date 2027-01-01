"""Offline before/after comparison. No changes to the source Jobs or their manifests."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from analysis.report_t03 import table
from experiments.questions import TASKS
from experiments.reference import encode
from tests.fixtures import path_audit, path_audit_v4
from tests.fixtures.real_atif import LABELS, digest, read, reference
from tests.test_real_paths import replay, score, verdict

# All case records (including answers, timing and source fields) and ranking pairs
# captured at 9d0d9a4 before changing any scorer file. No version field in the hash.
SIMULATED_V5 = "b683f148b72e5efd312ad74a8e595ea7fd081786689385a969b7fa6bbb69120c"


def simulate():
    with ExitStack() as stack:
        for target in ("socket.socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
            stack.enter_context(patch(target, side_effect=AssertionError("offline only")))
        path_audit.out.clear()
        path_audit_v4.results.clear()
        path_audit_v4.saved.clear()
        path_audit_v4.ranks.clear()
        old = path_audit.scenarios().copy()
        new = path_audit_v4.run()
        cases = old + new["cases"]
        fingerprint = digest(encode(dict(cases=cases, ranks=new["rankings"])))
        if fingerprint != SIMULATED_V5:
            raise ValueError("A simulated verdict or ranking changed relative to v5")
        return dict(
            cases=len(cases),
            unknown=sum(r["match"] is None for r in cases),
            rank_pairs=sum("ranks" in r for r in old) + len(new["rankings"]),
            sha256=fingerprint,
        )


def verify_original(folder, cases):
    """Optionally check the private, unredacted observations against the portable fixture."""
    original = read(folder / "comparison.json")
    if original["version"] != "production-atif-v5":
        raise ValueError("expected original v5 comparison")
    by_sha = {case["original_sha256"]: case for case in cases}
    for record in original["real_trials"]:
        r = record["manual"]
        src = Path(r["trace"])
        case = by_sha.pop(digest(src.read_bytes()))
        for tag, supplied in [("v5", record["auto"]), ("expected", r)]:
            if any(supplied.get(k) != v for k, v in case[tag].items()):
                raise ValueError("saved comparison changed")
        grading = reference(r["task"])
        if read(Path(r["ref"]))["boards"] != grading.boards:
            raise ValueError("different original reference")
        answer = Path(r["answer_path"]).read_bytes()
        receipt = Path(r["receipt_path"]).read_bytes()
        if digest(answer) != r["answer_digest"] or receipt != (digest(answer) + "\n").encode():
            raise ValueError("different original submission")
        with (
            patch("socket.socket.connect", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            result = score(read(src), answer.decode(), receipt.decode(), grading)
        actual = verdict(result)
        if any(case["actual"][k] != v for k, v in actual.items()):
            raise ValueError(f"redaction changed a verdict for {case['key']}")
        case["job_id"] = r["job_id"]
        case["trial_id"] = r["trial_id"]
        case["trajectory"] = str(src)
        case["evidence"] = result.get("process") or result.get("diagnostics")
    if by_sha:
        raise ValueError("missing original observations")


def display(row):
    bits = row["components"]
    if not bits or None in bits:
        return "未知"
    return f"{sum(bits) / 3:.1%}"


def summarize(rows, version):
    scored = [r[version] for r in rows if r[version]["rank"] is not None]
    strict = [r[version]["strict"] for r in rows if r[version]["strict"] is not None]
    return dict(
        valid=len(rows),
        known=len(scored),
        mean=(sum(sum(r["components"]) for r in scored) / (3 * len(scored)) if scored else None),
        perfect=sum(all(r["components"]) for r in scored),
        strict_known=len(strict),
        ideal=sum(strict),
        post_verified=sum(r[version]["post_verified_step"] is not None for r in rows),
    )


def compare(original=None):
    baseline = simulate()
    cases = replay()
    if original:
        verify_original(original, cases)
    for row in cases:
        row["differences"] = [k for k in row["expected"] if row["actual"][k] != row["expected"][k]]
    stats = {version: summarize(cases, version) for version in ("v5", "actual", "expected")}
    return dict(
        version="production-atif-v6",
        source_digest=digest(LABELS.read_bytes()),
        simulated=baseline,
        stats=stats,
        verified_original=bool(original),
        cases=cases,
    )


def report(result):
    cases = result["cases"]
    simulated = result["simulated"]
    lines = [
        "# 真实轨迹路径评分离线复算",
        "",
        f"production-atif-v5 → {result['version']}。六个题目各自排名，三项等权。名次为空表示证据不足，未知不作零分。",
        "",
        f"原模拟回归 {simulated['cases']} 条及 {simulated['rank_pairs']} 组排名均与基线一致。"
        f"其中 {simulated['unknown']} 条原判定为流程未知。",
        f"真实轨迹 {len(cases)} 条，答案正确 {sum(r['correct'] for r in cases)} 条。"
        f"与独立复判有差异的轨迹 {sum(bool(r['differences']) for r in cases)} 条。",
        "",
    ]
    if result["verified_original"]:
        lines += ["已同时核对脱敏夹具和原始 ATIF、榜单、提交文件及回执。", ""]
    lines += table(
        ["口径", "流程可判定", "已判定均值", "三项全中", "严格理想 / 严格可判定", "写后复核"],
        [
            [
                name,
                f"{s['known']}/{s['valid']}",
                f"{s['mean']:.1%}" if s["mean"] != None else "—",
                f"{s['perfect']}/{s['known']}",
                f"{s['ideal']}/{s['strict_known']}" if s["strict_known"] else "—",
                s["post_verified"],
            ]
            for name, key in [("v5", "v5"), ("v6", "actual"), ("盲审", "expected")]
            for s in [result["stats"][key]]
        ],
    )
    for t, title in TASKS.items():
        lines += [f"## {t.upper()} {title}", ""]
        detail = []
        for row in sorted(
            (r for r in cases if r["task"] == t), key=lambda r: (r["actual"]["rank"] or 999, r["group"])
        ):
            a, b, e = row["v5"], row["actual"], row["expected"]
            detail.append(
                [
                    row["group"],
                    row["channel"],
                    display(a),
                    a["rank"],
                    display(b),
                    b["rank"],
                    " ".join({0: "×", 1: "✓", None: "?"}[x] for x in (b["components"] or [None] * 3)),
                    {None: "未知", 1: "理想", 0: "非理想"}[b["strict"]],
                    display(e),
                    e["rank"],
                    "一致" if not row["differences"] else "、".join(row["differences"]),
                ]
            )
        lines += table(
            [
                "模型 × Harness",
                "服务渠道",
                "v5",
                "原名次",
                "v6",
                "新名次",
                "三项",
                "v6 严格",
                "盲审",
                "盲审名次",
                "全字段",
            ],
            detail,
        )
    lines += [
        "三项依次为站内发现、规范在先、JSON 取数。逐条比对三项、严格判定、排名和八个步骤字段。"
        "结果只衡量已见样本上的一致性，不代表未见轨迹上的可靠性。",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, help="Optional local directory with the original blind audit")
    parser.add_argument("--output", type=Path, help="Create a new directory for JSON and Markdown")
    args = parser.parse_args()
    result = compare(args.original)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / "comparison.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        (args.output / "comparison.md").write_text(report(result))
        print(args.output / "comparison.md")
    else:
        print(report(result))
    if any(r["differences"] for r in result["cases"]):
        raise SystemExit("unexpected verdict changes")
