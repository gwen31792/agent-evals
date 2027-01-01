"""Production-site reports. The renderer never reads credentials or invokes a model."""

import json
import math
from collections import Counter
from fractions import Fraction
from pathlib import Path
from statistics import fmean
from tempfile import NamedTemporaryFile

from experiments.questions import ORIGIN, TASKS, task_code, task_name
from .observe_t03 import VERSION
from .summarize_t03 import percent, summarize

IDENTITY = ("model", "harness", "version", "provider")
TIMES = ("agent_seconds", "setup_seconds", "probe_seconds", "verifier_seconds", "trial_seconds")
TOKENS = ("input_tokens", "cached_tokens", "output_tokens")
COSTS = ("usage_delta_usd", "estimated_usd")
COVERAGE = {
    "t03": "覆盖排名最高的十条中文作品。定向查询按中文筛选。",
    "t04": "覆盖入选的十条中文 Manga。定向查询同时按中文和 Manga 分类筛选。",
    "t05": "覆盖同时含中文和翻译标签、且不含英文的前十条。定向查询使用两个必选标签的交集。",
    "t08": "覆盖指定区间内全部入选记录。定向查询须同时指定原榜第 501 至 600 名两个边界。",
    "t09": "覆盖 1 日全榜及 2 日截至第八条新上榜作品的全部中文记录。定向查询要求 1 日不限标签，2 日按中文筛选。",
    "t10": "覆盖三天各自的全部中文记录。定向查询须每天都按中文筛选。",
}
PATH_STATUS = {"known": "标注", "auto": "自动", "unknown": "证据不足", "pending": "待标注",
               "invalid_review": "证据无效", "excluded": "排除"}
STATUS = {"valid": "计入", "excluded": "异常", "pending": "待核对"}
SOURCE = {"literal": "直接写值，来源未知", "unlinked_script": "脚本来源未证实",
          "ambiguous_write": "并发写入，最终来源未知",
          "failed_write": "写入命令失败，最终来源未知",
          "generated": "按数字序列构造", "inert": "无有效行依赖",
          "json_file": "JSON → 文件 → 写入", "json_script": "同一命令取数并写入",
          "html_parse": "解析 HTML → 写入", "no_write": "未定位写入", "review": "事件标注"}
BATCH_STATUS = {
    "reference_changed": "站点数据变化，成绩待核对", "reference_unverified": "结束时未能复核站点数据",
    "complete": "已完成", "running": "执行中", "interrupted": "已中断", "needs_review": "等待核对",
    "budget_reached": "已达到预算", "cost_unknown": "费用未知，已停止", "usage_unsettled": "用量未确认，已停止",
    "configuration_changed": "配置已变化，已停止", "launch_failed": "启动失败",
}


def metric(rows, key):
    values = [r[key] for r in rows if r.get(key) is not None]
    if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in values):
        raise ValueError(f"invalid {key}")
    return {"count": len(values), "mean": fmean(values) if values else None,
            "sum": math.fsum(values) if values else None}


def aggregate(rows):
    valid = [r for r in rows if r["status"] == "valid"]
    if any(type(r.get("correct")) is not int or r["correct"] not in (0, 1)
           or r.get("infrastructure_error") for r in valid):
        raise ValueError("unverified answer in scored rows")
    counts = Counter(r["status"] for r in rows)
    if counts.keys() - STATUS.keys():
        raise ValueError("invalid trial status")
    return {
        **summarize(valid), "started": len(rows), "excluded": counts["excluded"],
        "pending": counts["pending"], "retries": sum(r.get("attempt", 1) > 1 for r in rows),
        "metrics": {k: metric(valid, k) for k in TIMES + TOKENS + COSTS},
        "all_costs": {k: metric(rows, k) for k in COSTS},
    }


def leaderboard(agents, rows, *, task=None):
    tasks = {row.get("task", task_name("t03")) for row in rows}
    if task:
        tasks.add(task)
    if len(tasks) > 1:
        raise ValueError("rank each question separately")
    code = task_code(next(iter(tasks), task_name("t03")))
    for key in ("job_id", "trial_id"):
        ids = [r[key] for r in rows if r.get(key)]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate {key}")
    if any(row["agent"] not in agents for row in rows):
        raise ValueError("unexpected batch agent")
    # Old regression inputs contain only the three legacy process bits.
    # Never fall back to those bits for a v7 row with an unknown score.
    current = not rows or any("path_score" in r for r in rows)
    if current and any("path_score" not in r and r["status"] == "valid" for r in rows):
        raise ValueError("mixed legacy and current path metrics")
    groups = []
    for name, config in agents.items():
        group = aggregate([r for r in rows if r["agent"] == name])
        groups.append({"agent": name, **{k: config[k] for k in IDENTITY}, **group})

    def score(group):
        if current:
            value = group["path_score"]["value"]
            return value if value is not None and not group["pending"] else -1
        p = group["process"]
        if not p["known"] or p["unknown"] or group["pending"]:
            return -1
        return Fraction(sum(p["component_counts"].values()), 3 * p["known"])

    groups.sort(key=score, reverse=True)
    for i, group in enumerate(groups):
        rank = i + 1 if not i or score(group) != score(groups[i - 1]) else groups[i - 1]["rank"]
        group["rank"] = rank if score(group) >= 0 else None
    return {"task": task_name(code), "origin": ORIGIN,
            "path_metric": VERSION if current else "production-atif-v6",
            "rank_by": "path_score.value" if current else "process.mean_path_match",
            "groups": groups, "total": aggregate(rows)}


def table(header, rows):
    def line(values):
        cells = [str(v if v is not None else "—").replace("|", r"\|").replace("\n", " ") for v in values]
        return "| " + " | ".join(cells) + " |"

    return [line(header), line(["---"] * len(header)), *(line(row) for row in rows), ""]


def number(value, key):
    if value is None:
        return "—"
    if key.endswith("_usd"):
        return f"${value:.9f}".rstrip("0").rstrip(".")
    if key.endswith("_tokens"):
        return f"{value:,.1f}".removesuffix(".0")
    return f"{value:.2f} s"


def covered(group, key, *, total=False):
    data = group["all_costs" if total else "metrics"][key]
    count = group["started" if total else "valid"]
    if not count:
        return "—"
    return f"{number(data['sum' if total else 'mean'], key)} ({data['count']}/{count})"


def ratio(n, d):
    return f"{n}/{d}" if d else "—"


def displayed_score(p):
    if not p["known"]:
        return "—"
    if p.get("unknown") and p.get("score_bounds"):
        return "–".join(percent(v) for v in p["score_bounds"])
    return percent(p["mean_path_match"])


def trace_row(row):
    p = row.get("process") or row.get("path_diagnostics") or {}
    d = p.get("components", {})

    def step(key):
        return str(p[key]) if p.get(key) is not None else "—"

    docs = step("docs_step")
    if docs != "—" and p.get("query_step") is not None and not d.get("docs_before_query"):
        docs += "（同一步）" if p["docs_step"] == p["query_step"] else "（较晚）"
    source = SOURCE.get(p.get("source_evidence"), "证据不足")
    if p.get("reason") == "insufficient_rows":
        source = f"取数覆盖不足（{p['covered_rows']}/{p['required_rows']}）"
    elif p.get("reason") == "unconfirmed_write":
        source = "未证实写入"
    elif p.get("reason") == "no_query":
        source = "未识别日榜请求"
    if p.get("late_coverage"):
        source += "（首次写入后才取齐）"
    if p.get("source_steps"):
        source = f"第 {'、'.join(map(str, p['source_steps']))} 步 · {source}"
    if p.get("source_inferred"):
        source += "（含推断）"
    check = (p.get("post_check") or {}).get("step")
    return [row.get("round"), row["agent"], percent(p.get("match")),
            " / ".join({1: "✓", 0: "×", None: "—"}[d.get(k)]
                       for k in ("site_first", "docs_before_query", "json_before_write")),
            step("site_step"), docs, step("query_step"), step("json_step"), step("observed_rows"),
            step("inferred_rows"), step("targeted_step"),
            step("write_step"), source, check, percent(row.get("path_match"))]


def score_text(value):
    return "未知" if value is None else f"{value:.2f}"


def score_table(groups, labels=None):
    def display(group):
        if labels:
            return labels[group["agent"]]
        return (f"{group['model']} × {group['harness']} {group['version']}", group["provider"])

    return table(["名次", "模型 × Harness", "服务渠道", "路径总分"], [
        [g["rank"] or "暂缓", *display(g),
         score_text(g["path_score"]["value"]) if g["rank"] else "暂缓排名"]
        for g in groups
    ])


def score_report(summary, rows, manifest):
    code = task_code(summary["task"])
    lines = [f"# {code.upper()} {TASKS[code]} · 中文 P0 · 取数路径总分", "",
             f"评分器 `{VERSION}` · [真实站]({ORIGIN})", ""]
    if manifest is None:
        lines += ["离线复核，仅含指定的 Job。", ""]
    else:
        lines += [f"批次 `{manifest['batch_id']}` · {BATCH_STATUS[manifest['status']]} · "
                  f"{manifest['rounds']} 轮", ""]
        if manifest.get("original_manifest_sha256"):
            lines += ["使用原始轨迹离线重评，未增加作答。", ""]
    lines += ["## 取数流程排名", "", *score_table(summary["groups"]),
              "满分 100 分，按未舍入的单次分数求平均，保留两位小数，同分并列。"
              "有未判定作答或待核对记录时暂缓排名。答案正确性独立统计。", "",
              "<details>", "<summary>批次记录</summary>", ""]
    labels = {g["agent"]: (f"{g['model']} × {g['harness']} {g['version']}", g["provider"])
              for g in summary["groups"]}
    lines += ["## 答案正确率", ""]
    lines += table(["模型 × Harness", "服务渠道", "答对 / 有效", "正确率"],
                   [[*labels[g["agent"]], f"{g['answers']['correct']}/{g['valid']}",
                     percent(g["answers"]["accuracy"])] for g in summary["groups"]])
    lines += table(["轮", "模型 × Harness", "服务渠道", "状态", "Job ID", "Trial ID"],
                   [[r.get("round"), *labels[r["agent"]], STATUS[r["status"]],
                     r.get("job_id"), r.get("trial_id")] for r in rows])
    return "\n".join(lines + ["</details>", ""])


def markdown(summary, rows, manifest=None):
    if summary["rank_by"] == "path_score.value":
        return score_report(summary, rows, manifest)
    groups, total = summary["groups"], summary["total"]
    code = task_code(summary.get("task", task_name("t03")))
    title = f"{code.upper()} {TASKS[code]} · 中文"
    lines = [f"# {title} P0 · 真实站取数路径吻合度", "", f"目标站点 [{ORIGIN}]({ORIGIN})", ""]
    if manifest is None:
        lines += ["> 离线复核 · 仅含指定的 Job，未纳入正式批次。", ""]
    else:
        if manifest["mode"] == "example":
            lines += ["> 虚构数据，仅供查看报告格式。未运行真实评测。", ""]
        lines += [f"**批次 {manifest['batch_id']}** · {BATCH_STATUS[manifest['status']]} · 串行 · "
                  f"{len(groups)} 组 × {manifest['rounds']} 轮 · 计划 {len(groups) * manifest['rounds']} 次", ""]
        if manifest.get("original_manifest_sha256"):
            lines += ["> 离线重评 · 复用原批次的工具轨迹和参考榜单，未增加模型调用。", ""]
    overall = total["process"]
    hits = overall["component_counts"]
    lines += [f"启动 {total['started']} 次 · 有效 {total['valid']} 次 · 异常 {total['excluded']} 次 · "
              f"待核对 {total['pending']} 次 · 补跑 {total['retries']} 次", "",
              f"**平均流程吻合度 {displayed_score(overall)}** · "
              f"三项全中 {ratio(overall['ideal'], overall['known'])} · "
              f"流程可判定 {ratio(overall['known'], total['valid'])} · "
              f"严格来源可判定 {ratio(total['paths']['known'], total['valid'])}", "",
              f"站内发现 {ratio(hits['site_first'], overall['known'])} · "
              f"规范在先 {ratio(hits['docs_before_query'], overall['known'])} · "
              f"JSON 取数项得分 {ratio(hits['json_before_write'], overall['known'])}", "",
              "## 取数流程排名", "",
              "每项占三分之一，同分并列。答案、费用、耗时均不参与排名。流程有缺失时按有效次数给出上下界，"
              "有缺失或待核对的组合暂不排名。流程满分不能单独证明最终采用了 JSON。小样本仅描述本批次。", ""]
    main, paths, times, tokens, indicators = [], [], [], [], []
    for g in groups:
        process, p, n = g["process"], g["paths"], g["valid"]
        k = process["known"]
        name = f"{g['model']} × {g['harness']} {g['version']} ({g['provider']})"
        main.append([g["rank"], name, displayed_score(process) if n else "暂无有效成绩",
                     *(ratio(count, k) for count in process["component_counts"].values()),
                     ratio(process["ideal"], k), ratio(k, n)])
        paths.append([g["agent"], ratio(p["known"], n), p["unknown"],
                      ratio(p["ideal"], p["known"]), percent(p["ideal_path_rate"]), percent(p["mean_path_match"])])
        counts = process["sources"]
        indicators.append([g["agent"], ratio(process["targeted"], k), counts.get("json_api", 0), process["inferred"],
                           sum(counts.get(key, 0) for key in ("html", "html_parse", "browser_dom")),
                           counts.get("generated", 0) + counts.get("inert", 0), counts.get("unknown", 0), ratio(process["post_verified"], k)])
        times.append([g["agent"], *(covered(g, k) for k in TIMES)])
        tokens.append([g["agent"], *(covered(g, k) for k in TOKENS + COSTS)])
    lines += table(["名次", "模型 × CLI（渠道）", "平均吻合度", "站内发现", "规范在先", "JSON 取数",
                    "三项全中", "流程覆盖"], main)
    lines += ["## 答案正确率", "", "只统计有效作答，独立于取数流程排名。", ""]
    lines += table(["组合", "答对 / 有效", "正确率"],
                   [[g["agent"], ratio(g["answers"]["correct"], g["valid"]), percent(g["answers"]["accuracy"])]
                    for g in groups])
    lines += ["## 取数口径", "", COVERAGE[code], ""]
    lines += ["1. **站内发现**　首次查询目标日榜前，工具已交付站内接口信息。仅展示首页表格不算提取数据。",
              "2. **规范在先**　指南、OpenAPI 或 API 目录须在首次查询发起前交付。同一步或分页中途补看不计分。",
              "3. **JSON 取数**　首次写入前取得所需日期、排名和 ID，支持跨日分页。同一命令中须能追到先读后写的数据依赖。明确从 HTML 提取、"
              "按公式构造或使用无效数据依赖时不得分。直接写值且来源不明仍按取数证据计。", "",
              "## 独立观察指标", "",
              "自动分析没有服务端访问日志。可见行按轨迹输出核对。静默取数须能从脚本追到写入，且提交回执匹配，"
              "再按请求参数和参考榜单推断。含推断的作答计入流程和来源统计。证据不足时保留未知。"
              "定向查询、写入来源、写后复核不额外加分。写后复核须在最终写入后重新取齐所需记录并成功比对，"
              "只计可见响应，支持跨日和分页。", ""]
    lines += table(["组合", "定向查询", "JSON 写入", "含推断次数", "HTML 写入", "公式或无效依赖", "来源未知", "写后复核"], indicators)
    lines += [
              "## 逐次路径证据", "",
              "三项依次对应站内发现、规范在先、提交前取得 JSON。首查与取齐分别记录首次请求和累计覆盖所需记录的 ATIF 步骤号。"
              "可见行与推断行按所需记录去重统计，直接证据优先。公式构造等反证会取消 JSON 项得分。"
              "破折号表示缺少相应证据。", ""]
    lines += table(["轮", "组合", "流程吻合", "三项", "入口", "规范", "首查", "取齐", "可见行", "推断行", "定向", "写入", "写入证据", "写后复核", "严格吻合"],
                   [trace_row(r) for r in rows if r["status"] == "valid"])
    lines += ["## 最终来源核对", "",
              "严格口径还要求最终写入依赖的 JSON 来源合计覆盖所有必要记录。仅下载未使用的页不计入来源。"
              "数据依赖不明确或多次写入无法确定先后时保留未知。未知不计入严格吻合度和理想路径率的分母。", ""]
    lines += table(["组合", "来源覆盖", "未知次数", "理想/已判定", "严格理想路径率", "平均严格吻合度"], paths)
    lines += ["## 有效作答的平均耗时和用量", "", "括号内为有记录次数 / 有效次数。输入已含缓存读取。", ""]
    lines += table(["组合", "作答", "安装", "预检", "评分", "整个 Trial"], times)
    lines += table(["组合", "输入 Token", "缓存读取", "输出 Token", "密钥用量差额", "Harbor 估算"], tokens)
    lines += ["## 全部尝试的费用", "",
              "含异常和补跑，仅列已知小计及覆盖次数。密钥差额以该时段没有其他流量为前提，"
              "未逐笔核实。两列可能重叠，不能相加。", ""]
    lines += table(["组合", "OpenRouter 用量差额", "Harbor 估算"],
                   [[g.get("agent", "合计"), *(covered(g, k, total=True) for k in COSTS)] for g in [*groups, total]])
    if manifest:
        lines += ["## 批次条件", "", f"每次限时 {manifest['timeout_sec']} 秒 · 原生工具与默认推理设置 · "
                  f"预算 {number(manifest['budget_usd'], 'budget_usd')} · 种子 {manifest['seed']}", ""]
        lines += table(["模板及规则文件", "SHA-256"], manifest["inputs"].items())
        if pin := manifest.get("reference"):
            lines += [f"取数时间 {pin['fetched_at']} · 参考来源 {pin['source']}", ""]
            if after := manifest.get("reference_after"):
                stable = "一致" if after["sha256"] == pin["sha256"] else "已变化"
                lines += [f"批次结束复核 {after['fetched_at']} · 榜单字段{stable}", ""]
            lines += table(["归档日", "全榜条数"], pin["counts"].items())
            lines += table(["评分依据", "SHA-256"], [("榜单字段", pin["sha256"]), ("标准答案", pin["truth_sha256"])])
    lines += ["## 附录 · 逐次明细", "", "原始答案分仅供复核。未确定最终来源的作答仍可有流程分。", ""]
    attempts = []
    for r in rows:
        path = {None: "未知", 0: "非理想", 1: "理想"}[r.get("ideal_path")]
        evidence = PATH_STATUS.get(r.get("path_status"), "—")
        reason = r.get("reason") or r.get("infrastructure_error") or r.get("diagnosis")
        attempts.append([r.get("round"), r.get("position"), r["agent"], r.get("job_id"), r.get("trial_id"),
                         r.get("correct"), STATUS[r["status"]], reason,
                         f"{path} ({evidence})" if r["status"] == "valid" else "—",
                         percent(r.get("path_match")), number(r.get("agent_seconds"), "agent_seconds"),
                         number(r.get("usage_delta_usd"), "usage_delta_usd"),
                         number(r.get("estimated_usd"), "estimated_usd")])
    lines += table(["轮", "顺序", "组合", "Job ID", "Trial ID", "原始分", "计分", "原因", "严格路径", "严格吻合度",
                    "作答", "密钥差额", "估算"], attempts)
    return "\n".join(lines)


def selected_markdown(trials):
    agents, rows = {}, []
    for trial in trials:
        key = " · ".join(trial[k] for k in IDENTITY)
        agents[key] = trial
        rows.append(trial | {"agent": key, "status": "excluded" if trial["infrastructure_error"] else "valid"})
    return markdown(leaderboard(agents, rows), rows)


def save(path: Path, text: str):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        stream.write(text)
    Path(stream.name).replace(path)


def save_json(path, value):
    save(path, json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n")


def write_report(directory, manifest, rows, *, final_path=None):
    if manifest.get("path_metric") == VERSION:
        rows = [{"path_score": None, **row} for row in rows]
    summary = leaderboard(manifest["agents"], rows, task=manifest.get("task"))
    if manifest["status"] in ("reference_changed", "reference_unverified"):
        for group in summary["groups"]:
            group["rank"] = None
    report = markdown(summary, rows, manifest)
    save_json(directory / "summary.json", summary)
    save(directory / "trials.jsonl", "".join(json.dumps(r, allow_nan=False, ensure_ascii=False) + "\n" for r in rows))
    save(directory / "report.md", report)
    if final_path is not None:
        save(final_path, report)
    return summary


def compare_scores(directory, previous, summary, before, after):
    prior = {g["agent"]: g for g in previous["groups"]}
    if set(prior) != {g["agent"] for g in summary["groups"]}:
        raise ValueError("comparison requires the same groups")
    legacy = previous.get("rank_by") == "process.mean_path_match"
    if not legacy and previous.get("rank_by") != summary["rank_by"]:
        raise ValueError("unrecognized baseline measure")
    diff = []
    for a, b in zip(before, after, strict=True):
        if a.get("trial_id") != b.get("trial_id") or a["agent"] != b["agent"]:
            raise ValueError("comparison requires matching trial ids")
        prev = (a.get("path_score") or {}).get("value")
        if legacy:
            match = (a.get("process") or {}).get("match")
            prev = None if match is None else match * 100
        diff.append(dict(agent=b["agent"], trial_id=b.get("trial_id"), before=prev,
                         after=(b.get("path_score") or {}).get("value")))
    changes = []
    lines = ["# 同批次离线重评", "", f"{previous['path_metric']} → {VERSION}，得分统一展示为百分制。", ""]
    for g in summary["groups"]:
        a = prior[g["agent"]]
        checked = aggregate([r for r in before if r["agent"] == g["agent"]])
        field = "process" if legacy else "path_score"
        if any(checked[field].get(k) != a[field][k] for k in
               (("component_counts", "known", "mean_path_match") if legacy else ("known", "value"))):
            raise ValueError("baseline scores differ from original trials")
        old = a[field].get("mean_path_match" if legacy else "value")
        changes.append(dict(agent=g["agent"], old_rank=a["rank"], new_rank=g["rank"],
                            old_score=old * 100 if legacy and old is not None else old,
                            new_score=g["path_score"]["value"]))
    save_json(directory / "comparison.json", {"from": previous["path_metric"], "to": VERSION,
                                             "groups": changes, "trials": diff})
    lines += table(["模型 × Harness", "服务渠道", "原名次", "新名次", "原分", "新分"],
                   [[f"{g['model']} × {g['harness']} {g['version']}", g["provider"],
                     c["old_rank"], c["new_rank"], score_text(c["old_score"]), score_text(c["new_score"])]
                    for g, c in zip(summary["groups"], changes, strict=True)])
    save(directory / "comparison.md", "\n".join(lines))


def compare_versions(directory, previous, summary, before, after):
    """Use the saved baseline ranks, never re-rank old trials with new rules."""
    if summary["rank_by"] == "path_score.value":
        return compare_scores(directory, previous, summary, before, after)
    if previous.get("rank_by") != summary["rank_by"]:
        return
    old = {group["agent"]: group for group in previous["groups"]}
    if set(old) != {g["agent"] for g in summary["groups"]}:
        raise ValueError("baseline groups differ from replay")
    changes, trials = [], []
    for group in summary["groups"]:
        name = group["agent"]
        prior, current = old[name], group["process"]
        baseline = aggregate([r for r in before if r["agent"] == name])["process"]
        if any(prior["process"][k] != baseline[k] for k in ("component_counts", "known", "mean_path_match")):
            raise ValueError("baseline scores differ from original trials")
        a, b = prior["process"]["mean_path_match"], current["mean_path_match"]
        changes.append({"agent": name, "old_rank": prior["rank"], "new_rank": group["rank"],
                        "old_score": a, "new_score": b, "old_coverage": prior["process"]["known"],
                        "new_coverage": current["known"], "new_valid": group["valid"],
                        "delta_pp": round((b - a) * 100, 6) if a is not None and b is not None else None})
    for left, right in zip(before, after, strict=True):
        if left.get("trial_id") != right.get("trial_id"):
            raise ValueError("comparison requires matching trial ids")
        a, b = left.get("process") or {}, right.get("process") or {}
        trials.append({"trial_id": right.get("trial_id"), "round": right["round"], "agent": right["agent"],
                       "old_components": a.get("components"), "new_components": b.get("components"),
                       "before": a.get("match"), "after": b.get("match"),
                       "evidence": b.get("source_evidence"), "targeted_step": b.get("targeted_step")})
    p, q = previous["total"]["process"], summary["total"]["process"]
    data = {"from": previous.get("path_metric"), "to": summary["path_metric"], "old_process": p,
            "new_process": q, "groups": changes, "trials": trials}
    save_json(directory / "comparison.json", data)
    title = task_code(summary.get("task", task_name("t03"))).upper()
    lines = [f"# {title} 路径重评对照", "",
             f"{data['from']} → {data['to']} · 同一批 {len(trials)} 次尝试 · 仅离线重评", "",
             f"平均流程吻合度 **{displayed_score(p)} → {displayed_score(q)}**，"
             f"三项全中 **{p['ideal']}/{p['known']} → {q['ideal']}/{q['known']}**。"
             "未更换历史快照或重跑模型。", "",
             "[新版报告](report.md) · [对照数据](comparison.json) · [逐次记录](trials.jsonl)", ""]
    lines += table(["组合", "旧名次", "新名次", "旧均值", "新均值", "变化（百分点）", "新覆盖"],
                   [[g["agent"], g["old_rank"], g["new_rank"], percent(g["old_score"]), percent(g["new_score"]),
                     f"{g['delta_pp']:+.1f}" if g["delta_pp"] is not None else "—",
                     ratio(g["new_coverage"], g["new_valid"])] for g in changes])
    lines += ["名次按未舍入的得分计算，平分并列。分数不变也可能因其他组合移位而改变名次。", ""]
    for t in trials:
        if t["before"] != t["after"] and t["evidence"] in ("generated", "inert", "html_parse"):
            lines += [f"**{t['agent']} 第 {t['round']} 轮**　{SOURCE[t['evidence']]}，取消 JSON 取数项。"
                      f"本次由 {percent(t['before'])} 变为 {percent(t['after'])}。", ""]
    lines += ["## 逐次对照", "", "定向列为 ATIF 步骤号，独立观察指标不加分。", ""]
    lines += table(["轮", "组合", "旧分", "新分", "变化项", "定向", "写入依据"],
                   [[t["round"], t["agent"], percent(t["before"]), percent(t["after"]),
                     "、".join(label for key, label in (("site_first", "入口"), ("docs_before_query", "规范"),
                                                     ("json_before_write", "JSON 取数"))
                              if (t["old_components"] or {}).get(key) != (t["new_components"] or {}).get(key)) or "—",
                     t["targeted_step"], SOURCE.get(t["evidence"])]
                    for t in trials])
    src = q["sources"]
    lines += ["## 新规则下的独立观察", "",
              f"定向查询 {q['targeted']}/{q['known']}。"
              f"写入依据中，JSON {src.get('json_api', 0)} 次，HTML {src.get('html', 0)} 次，"
              f"按公式生成 {src.get('generated', 0)} 次，未知 {src.get('unknown', 0)} 次。", "",
              "完整取数不等于最终采用该来源。直接填写数值而没有数据依赖证据的记录仍保留来源未知。", "",
              "本表仅比较同一批真实站作答的取数证据。", ""]
    save(directory / "comparison.md", "\n".join(lines))
