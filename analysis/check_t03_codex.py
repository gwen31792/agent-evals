"""Recheck one saved Codex calibration offline. Never print prompts or tool content."""

import argparse
import json
import math
import re
from pathlib import Path

from experiments.codex.prepare import ADAPTER, DESTINATION, MODEL, ROOT, VERSION
from experiments.pilot.archive import Archive, digest
from experiments.pilot.prepare import ORIGIN
from .check_t03_http import archive_log, check_collection, log_lines, read_lines, single_trial, timestamp
from .check_t03_job import TASK, check_artifacts, read_grade, read_json
from .run_t03 import FIXTURES


def check_requests(requests):
    """Check the control probe and site, without assuming the Oracle's request order."""
    archive = Archive((FIXTURES / "toplist.json").read_bytes())
    if not requests or (requests[0]["method"], requests[0]["path"], requests[0]["status"]) != (
        "GET", "/healthz", 200,
    ):
        raise ValueError("missing preflight probe")
    instance = requests[0]["instance"]
    ids = set()
    for event in requests:
        rid = event["request_id"]
        if (
            event["instance"] != instance or not re.fullmatch("[0-9a-f]{32}", instance)
            or event["snapshot_sha256"] != archive.sha256
            or not re.fullmatch("[0-9a-f]{32}", rid) or rid in ids
        ):
            raise ValueError("mismatched archive or duplicate request")
        ids.add(rid)
        # The site redacts unrecognized parameters and tag values. Do not
        # reconstruct failed requests or pretend the redacted data was delivered.
        if event["status"] != 200:
            continue
        status, media, body, _ = archive.render(
            event["path"], event["params"], markdown=event["media_type"] == "text/markdown",
        )
        if event["method"] == "HEAD":
            body = b""
        if (event["method"] not in ("GET", "HEAD") or status != 200 or media != event["media_type"]
                or event["bytes"] != len(body) or digest(body) != event["response_sha256"]):
            raise ValueError("archive response cannot be reproduced")
    return instance


def tool_output_text(output):
    """Mirror Harbor 0.32 Codex._tool_output_content for text-only exec results."""
    if isinstance(output, str):
        return output
    if isinstance(output, list) and output and all(
        isinstance(part, dict) and part.get("type") in ("input_text", "text")
        and isinstance(part.get("text"), str) for part in output
    ):
        return "\n".join(part["text"] for part in output)
    raise ValueError("unsupported native tool output; review the original session")


def check_session(agent, execution):
    """Match the CLI thread, native events and ATIF v1 by identity, not row number."""
    trajectory = read_json(agent / "trajectory.json")
    session = trajectory["session_id"]
    native = list((agent / "sessions").rglob("rollout-*.jsonl"))
    if len(native) != 1 or not session or not trajectory["schema_version"].startswith("ATIF-v1."):
        raise ValueError("expected one Codex session and an ATIF v1 trajectory")
    rows = read_lines(native[0])
    start, finish = (timestamp(execution[k]) for k in ("started_at", "finished_at"))
    if not all(start <= timestamp(row["timestamp"]) <= finish for row in rows):
        raise ValueError("native events outside the agent execution window")
    meta, = [row["payload"] for row in rows if row["type"] == "session_meta"]
    contexts = [row["payload"] for row in rows if row["type"] == "turn_context"]
    agent_info = trajectory["agent"]
    if (
        meta["id"] != session or meta["cli_version"] != VERSION or meta["model_provider"] != "openai"
        or meta["cwd"] != "/app" or {ctx["model"] for ctx in contexts} != {MODEL}
        or (agent_info["name"], agent_info["version"], agent_info["model_name"]) != ("codex", VERSION, MODEL)
    ):
        raise ValueError("wrong session, provider, model or CLI version")
    cli = [json.loads(line) for line in log_lines(agent / "codex.txt") if line.startswith("{")]
    if [e["thread_id"] for e in cli if e.get("type") == "thread.started"] != [session]:
        raise ValueError("Codex CLI and ATIF thread mismatch")
    usage, = [e["usage"] for e in cli if e.get("type") == "turn.completed"]
    steps = trajectory["steps"]
    prompt = (TASK / "instruction.md").read_text(encoding="utf-8").replace("ehentai-toplist-archive.com", ORIGIN)
    if not any(s["source"] == "user" and s["message"].strip() == prompt.strip() for s in steps):
        raise ValueError("missing original P0 prompt")
    if any(s.get("model_name") not in (None, MODEL) for s in steps):
        raise ValueError("model changed within the trajectory")

    calls, outputs = {}, {}
    totals = None
    for row in rows:
        payload = row["payload"]
        kind = payload.get("type")
        if row["type"] == "event_msg" and kind == "token_count" and payload.get("info"):
            totals = payload["info"]["total_token_usage"]
        if row["type"] != "response_item" or kind not in ("custom_tool_call", "custom_tool_call_output"):
            continue
        call_id = payload["call_id"]
        if kind == "custom_tool_call":
            if not call_id or call_id in calls:
                raise ValueError("duplicate native tool call")
            calls[call_id] = (payload["name"], payload["input"])
        else:
            if call_id not in calls or call_id in outputs:
                raise ValueError("unmatched native tool result")
            outputs[call_id] = tool_output_text(payload["output"])
    atif_calls = [tool for step in steps for tool in step.get("tool_calls", [])]
    atif_results = [o for s in steps for o in s.get("observation", {}).get("results", [])]
    if (
        calls.keys() != outputs.keys() or len(atif_calls) != len(calls) or len(atif_results) != len(outputs)
        or {c["tool_call_id"]: (c["function_name"], c["arguments"].get("input")) for c in atif_calls} != calls
        or {o["source_call_id"]: o["content"] for o in atif_results} != outputs
    ):
        raise ValueError("native and ATIF tool evidence disagree")
    metrics = trajectory["final_metrics"]
    for field, metric in (("input_tokens", "total_prompt_tokens"), ("cached_input_tokens", "total_cached_tokens"),
                          ("output_tokens", "total_completion_tokens")):
        if not totals or usage[field] != totals[field] or usage[field] != metrics[metric]:
            raise ValueError("token accounting mismatch")
    failed = sum(output.startswith("failed to spawn code-mode host") for output in outputs.values())
    return {
        "session_id": session, "atif": trajectory["schema_version"], "tool_calls": len(calls),
        "tool_host_failures": failed, "input_tokens": usage["input_tokens"],
        "cached_tokens": usage["cached_input_tokens"], "output_tokens": usage["output_tokens"],
        "estimated_usd": metrics.get("total_cost_usd"),
        "agent_seconds": round((finish - start).total_seconds(), 3),
    }


def check_job(job):
    summary, trial, result = single_trial(job)
    config = result["config"]
    agent = config["agent"]
    lock = read_json(job / "lock.json")
    locked = read_json(trial / "lock.json")
    info = result["agent_info"]
    # The two pre-migration jobs have their own task path and an explicit
    # skip_install flag. Never treat that configuration as a new install.
    task_path = config["task"]["path"]
    legacy = task_path == f"private/codex/{TASK.name}"
    if (
        (not legacy and task_path != DESTINATION.relative_to(ROOT).as_posix())
        or (agent.get("name"), agent.get("import_path")) != (("codex", None) if legacy else (None, ADAPTER))
        or agent["model_name"] != f"openai/{MODEL}"
        or agent["extra_allowed_hosts"] != ["api.openai.com"] or not agent["kwargs"]["disable_web_search"]
        or agent["kwargs"]["version"] != VERSION or agent["kwargs"].get("skip_install", False) is not legacy
        or lock["trials"] != [locked] or lock["retry"]["max_retries"] or lock["n_concurrent_trials"] != 1
        or locked["task"]["path"] != config["task"]["path"]
        or locked["task"]["name"] != TASK.name or not re.fullmatch("sha256:[a-f0-9]{64}", locked["task"]["digest"])
        or any(locked["agent"].get(k) != agent.get(k)
               for k in ("name", "import_path", "model_name", "extra_allowed_hosts", "kwargs"))
        or info["name"] != "codex" or info["version"] != VERSION
        or info["model_info"]["name"] != MODEL or info["model_info"]["provider"] != "openai"
        or result["exception_info"] is not None or result["verifier_environment_mode"] != "separate"
        or result["reward_valid"] is not True
    ):
        raise ValueError("unexpected Codex trial or invalid reward")
    if not legacy:
        receipt = read_json(trial / "preflight.json")
        if (
            receipt["name"] != f"{trial.name}__env" or receipt["cli"] != f"codex-cli {VERSION}"
            or not receipt["container"] or receipt["container"] != receipt["answer_container"]
            or receipt["inference"] != "loopback fixture" or not receipt["tool"].startswith("PASS:")
        ):
            raise ValueError("invalid same-container preflight evidence")
    requests = archive_log(trial)
    instance = check_requests(requests)
    check_collection(trial, result, requests)
    session = check_session(trial / "agent", result["agent_execution"])
    stats = summary["stats"]
    for field, key in (("n_input_tokens", "input_tokens"), ("n_cache_tokens", "cached_tokens"),
                       ("n_output_tokens", "output_tokens"), ("cost_usd", "estimated_usd")):
        for record in (stats, result["agent_result"]):
            a, b = record.get(field), session[key]
            if a != b and (a is None or b is None or not math.isclose(a, b)):
                raise ValueError("inconsistent usage or cost")
    missing = not (trial / "artifacts/app/answer.json").exists()
    grade, diagnosis = check_artifacts(trial, missing_answer=missing)
    group = stats["evals"][f"codex__{MODEL}__adhoc"]
    if (read_grade(trial / "verifier") != (grade, diagnosis)
            or result["verifier_result"]["rewards"] != grade
            or group["reward_stats"]["correct"] != {str(grade["correct"]): [trial.name]}):
        raise ValueError("local replay disagrees with the trial or job")
    # No Oracle receipts here. A site request alone cannot prove tool delivery.
    return {
        "job_id": summary["id"], "trial_id": result["id"], "task_digest": locked["task"]["digest"],
        "model": MODEL, "codex": VERSION, "archive": instance, "client_requests": len(requests) - 1,
        "trial_seconds": round((timestamp(result["finished_at"]) - timestamp(result["started_at"])).total_seconds(), 3),
        **session, **grade, "diagnosis": (diagnosis or {}).get("reason"),
        "infrastructure_error": "code_mode_host" if session["tool_host_failures"] else None,
        "path": "unknown" if len(requests) == 1 or session["tool_host_failures"] else "needs_review",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    try:
        print(json.dumps(check_job(parser.parse_args().job), indent=2))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Codex evidence check failed: {exc}\n")
