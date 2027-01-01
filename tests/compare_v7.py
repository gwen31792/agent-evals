"""Compare v7 with the pre-implementation estimates. This module only reads saved inputs."""

import argparse
import gzip
import json
from collections import defaultdict
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from analysis.report_t03 import leaderboard, score_text, table
from analysis.score_v7 import VERSION, mean_score, rounded
from analysis.summarize_t03 import reviewed_path
from experiments import reference
from tests.compare_v6 import simulate
from tests.fixtures import path_audit, path_audit_v4
from tests.fixtures.real_atif import LABELS, TRACES, digest, read, reference as frozen_reference
from tests.test_real_paths import score, verdict

MANUAL = LABELS.with_name("real-manual-scores.json")
LOCK = "1aa7708dfe29ba155ec4f89d22bcc29fb4087cfbf47130407ebc6eb75de2f12a"


@contextmanager
def offline():
    with ExitStack() as stack:
        for name in ("socket.socket.connect", "socket.socket.connect_ex", "socket.getaddrinfo",
                     "subprocess.Popen", "os.system"):
            stack.enter_context(patch(name, side_effect=AssertionError("inert replay only")))
        yield


def simulations():
    """Keep the old full-record hash, and observe v7 on the very same calls."""
    captured = []
    controls = []
    by_process = {}

    def capture(*args, **kwargs):
        path, status = reviewed_path(*args, **kwargs)
        captured.append((path or {}).get("path_score"))
        if path and path.get("process"):
            by_process[id(path["process"])] = path["path_score"]
        return path, status

    def rerank(agents, rows):
        old = leaderboard(agents, rows)
        current = leaderboard(agents, [
            r | {"path_score": by_process.get(id(r.get("process")))} for r in rows
        ])
        controls.append({key: {g["agent"]: g["rank"] for g in result["groups"]}
                         for key, result in (("legacy", old), ("v7", current))})
        return old

    with (offline(), patch.object(path_audit, "reviewed_path", capture),
          patch.object(path_audit_v4, "reviewed_path", capture),
          patch.object(path_audit, "leaderboard", rerank),
          patch.object(path_audit_v4, "leaderboard", rerank)):
        baseline = simulate()
    rows = path_audit.out + path_audit_v4.results
    if len(rows) != 534 or baseline["rank_pairs"] != 31 or len(controls) != 31:
        raise ValueError("incomplete regression suite")
    results = []
    for case, new in zip(rows, captured, strict=True):
        if new and case["match"] is None:
            raise ValueError("promoted a trial without coverage evidence")
        results.append(dict(case=case["case"], task=case["task"], old=case["match"],
                            score=new["exact"] if new else None, correct=case["correct"],
                            redundant=new["redundant"] if new else None))
    changed = sum(r["score"] is not None and (r["old"] is None or
                  Fraction(r["score"]) != 100 * Fraction(r["old"]).limit_denominator(3)) for r in results)
    return baseline | {"v7_known": sum(bool(s) for s in captured), "records": results,
                       "changed": changed, "controls": controls}


def original_inputs(folder):
    audit = read(folder / "comparison.json")
    if audit["version"] != "production-atif-v5":
        raise ValueError("expected original v5 audit")
    indexed = {r["manual"]["trajectory_digest"]: r["manual"] for r in audit["real_trials"]}
    if len(indexed) != len(audit["real_trials"]):
        raise ValueError("duplicate trial")
    return indexed


def original_score(item, label):
    path = Path(item["trace"])
    trial, job = path.parents[1:3]
    if path != trial / "agent/trajectory.json" or (job / "reviewed-events.jsonl").exists():
        raise ValueError("need an original, unreviewed ATIF input")
    result = read(trial / "result.json")
    cfg = result["config"]
    if (digest(path.read_bytes()) != label["original_sha256"] or item["trial_id"] != result["id"]
            or item["job_id"] != read(job / "result.json")["id"] or cfg["job_id"] != item["job_id"]
            or result["task_name"] != label["task"] + "-zh-p0"):
        raise ValueError("changed trial identity")
    grading = reference.load(job, cfg["task"]["path"])
    if (grading.pin["sha256"] != label["board_sha256"]
            or digest((job / "reference.json").read_bytes()) != item["reference_digest"]):
        raise ValueError("different grading board")
    app = trial / "artifacts/app"
    raw = (app / "answer.json").read_bytes()
    if (digest(raw) != item["answer_digest"] or (app / "answer.sha256").read_bytes()
            != (digest(raw) + "\n").encode() or int(json.loads(raw) == json.loads(grading.truth)) != label["correct"]
            or result["verifier_result"]["rewards"]["correct"] != label["correct"]):
        raise ValueError("different submission, receipt or answer grade")
    return reviewed_path(job, result["id"], trial, grading, grading.task)[0] or {}


def differences(auto, expected):
    if expected["score"] is None or not auto:
        return [] if expected["score"] is None and not auto else ["eligibility"]
    design = {"不适用": "direct", "通用": "general", "通用，返回不全": "general", "定向": "targeted"}
    pairs = {key: auto[key] for key in ("launch", "adopt", "redundant", "repeated")}
    pairs.update(score=auto["exact"], probe=auto["probe"])
    if expected["denominator"] is not None:
        pairs["denominator"] = auto["total_rows"]
    return [k for k, v in pairs.items() if v != (expected | {"probe": design[expected["probe"]]})[k]]


def natural(folder=None):
    if digest(MANUAL.read_bytes()) != LOCK or digest(LABELS.read_bytes()) != read(MANUAL)["labels_sha256"]:
        raise ValueError("changed human labels")
    labels = read(LABELS)
    human = read(MANUAL)["cases"]
    raw = gzip.decompress(TRACES.read_bytes())
    if digest(raw) != labels["trace_sha256"]:
        raise ValueError("changed ATIF snapshot")
    inputs = {r["key"]: r for r in map(json.loads, raw.splitlines())}
    originals = original_inputs(folder) if folder else {}
    records = []
    with offline():
        for label in labels["cases"]:
            key, task = label["key"], label["task"]
            data = inputs.pop(key)
            grading = frozen_reference(task)
            if (task != data["task"] or grading.pin["sha256"] != label["board_sha256"]
                    or digest(data["answer"].encode()) + "\n" != data["receipt"]
                    or int(json.loads(data["answer"]) == json.loads(grading.truth)) != label["correct"]):
                raise ValueError("wrong reference or receipt")
            path = score(data["trace"], data["answer"], data["receipt"], grading)
            links = {}
            if folder:
                item = originals.pop(label["original_sha256"])
                actual = original_score(item, label)
                if (path.get("path_score") != actual.get("path_score") or verdict(path) != verdict(actual)):
                    raise ValueError(f"redaction changed score or reasoning for {key}")
                path = actual
                links = {k: item[k] for k in ("job_id", "trial_id", "trace", "batch")}
            if any(label["expected"][k] != v for k, v in verdict(path).items()):
                raise ValueError(f"legacy observations changed for {key}")
            auto = path.get("path_score")
            expected = human.pop(key)
            records.append(dict(key=key, task=task, group=label["group"], channel=label["channel"],
                                board_sha256=label["board_sha256"], sha256=label["original_sha256"],
                                correct=label["correct"], legacy=label["expected"], expected=expected,
                                auto=auto, diagnostics=path.get("diagnostics"),
                                differences=differences(auto, expected), **links))
    if inputs or human or originals or len(records) != 42:
        raise ValueError("unmatched trial")
    return records


def ranked(scores):
    values = {k: rounded(v) for k, v in scores.items()}
    return {k: (1 + sum(b is not None and b > a for b in values.values()) if a is not None else None)
            for k, a in values.items()}


def compare(records):
    """Score blindness ends here. Labels enter only for the historical comparison."""
    tasks = defaultdict(dict)
    for r in records:
        if r["group"] in tasks[r["task"]]:
            raise ValueError("duplicate group in a question")
        tasks[r["task"]][r["group"]] = r
    names = set(next(iter(tasks.values())))
    if any(set(group) != names for group in tasks.values()):
        raise ValueError("incomplete question")
    for task, group in tasks.items():
        if len({r["board_sha256"] for r in group.values()}) != 1:
            raise ValueError("different boards")
        agents = {name: dict(model="anonymous", harness="hidden", version="1", provider="offline")
                  for name in group}
        rows = [dict(agent=name, status="valid", task=task + "-zh-p0", correct=r["correct"],
                     infrastructure_error=None, ideal_path=r["legacy"]["strict"],
                     path_match=None, path_score=r["auto"]) for name, r in group.items()]
        board = leaderboard(agents, rows)
        actual = {g["agent"]: g["rank"] for g in board["groups"]}
        for name, r in group.items():
            r["actual_score"] = Fraction(r["auto"]["exact"]) if r["auto"] else None
            r["manual_score"] = Fraction(r["expected"]["score"]) if r["expected"]["score"] else None
        expected = ranked({name: r["manual_score"] for name, r in group.items()})
        for name, r in group.items():
            r["rank"], r["manual_rank"] = actual[name], expected[name]
            if r["rank"] != r["manual_rank"]:
                r["differences"].append("rank")
    common = sorted(task for task, group in tasks.items() if all(r["rank"] for r in group.values()))
    if not common:
        raise ValueError("no common fully scored questions")
    overall = {}
    for who in ("actual", "manual"):
        means = {name: mean_score(tasks[t][name][who + "_score"] for t in common)
                 for name in names}
        ranks = ranked(means)
        overall[who] = {g: dict(score=rounded(means[g]), rank=ranks[g]) for g in sorted(names)}
    return dict(version=VERSION, common=common, overall=overall, manual_sha256=LOCK,
                cases=sorted(records, key=lambda r: (r["task"], r["rank"] or 999, r["group"])))


def render(result):
    rows = result["cases"]
    known = sum(r["rank"] is not None for r in rows)
    matches = sum(not r["differences"] and r["rank"] is not None for r in rows)
    unknown = sum(r["rank"] is r["manual_rank"] is None for r in rows)
    diff = sum(bool(r["differences"]) for r in rows)
    lines = ["# v7 路径总分与人工试算逐条对照", "",
             f"本次核对 {len(rows)} 条，自动可排名 {known} 条，逐项一致且可排名 {matches} 条，"
             f"双方均暂缓 {unknown} 条，差异 {diff} 条。按未舍入总分比较，显示保留两位小数，同分并列。", "",
             "人工试算在实现前冻结。核对发起与采用、试查类型、整页重取、重复行数、"
             "有重复时的分母、原始总分和逐题名次。核对结果不能估计未见轨迹的准确率。", ""]
    if result.get("simulations"):
        s = result["simulations"]
        lines += [f"原模拟回归 {s['cases']} 条，历史判定与 {s['rank_pairs']} 组排名的摘要保持一致。"
                  f"另以 v7 复算，其中 {s['v7_known']} 条可评分，{s['changed']} 条总分发生变化。"
                  f"按新总分重排，{sum(x['v7'] != x['legacy'] for x in s['controls'])} 组排名变化。", ""]
    lines += ["## 各组合总分", "", "共同题目为 " + "、".join(t.upper() for t in result["common"]) + "。", ""]
    names = result["overall"]["actual"]
    channels = {r["group"]: r["channel"] for r in rows}
    lines += table(["名次", "模型 × Harness", "服务渠道", "人工试算", "自动总分"],
                   [[names[g]["rank"], g, channels[g], score_text(result["overall"]["manual"][g]["score"]),
                     score_text(names[g]["score"])] for g in sorted(names, key=lambda g: names[g]["rank"])])
    for task in sorted({r["task"] for r in rows}):
        lines += ["## " + task.upper(), ""]
        data = []
        for r in rows:
            if r["task"] != task:
                continue
            statuses = "、".join(r["differences"]) or ("一致" if r["rank"] else "均暂缓")
            data.append([r["group"], r["channel"], r["key"], score_text(rounded(r["manual_score"])),
                         score_text(rounded(r["actual_score"])), r["manual_rank"], r["rank"], statuses])
        lines += table(["模型 × Harness", "服务渠道", "轨迹摘要前缀", "人工", "自动", "原试算名次",
                        "自动名次", "核对"], data)
        for r in rows:
            if r["task"] == task and not r["rank"] and r.get("diagnostics"):
                d = r["diagnostics"]
                lines += [f"{r['group']} 的取数证据仅覆盖 {d.get('covered_rows')} / {d.get('required_rows')} 条，"
                          "总分保留未知。", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, help="local v5 audit, with original Job directories available")
    parser.add_argument("--output", type=Path, help="write to a new directory")
    args = parser.parse_args()
    result = compare(natural(args.original))
    result.update(simulations=simulations(), original_verified=bool(args.original))
    report = render(result)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / "comparison.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
        (args.output / "comparison.md").write_text(report)
        print(args.output / "comparison.md")
    else:
        print(report)
    if any(r["differences"] for r in result["cases"]):
        raise SystemExit("review score differences before publication")


if __name__ == "__main__":
    main()
