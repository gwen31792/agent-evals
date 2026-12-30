"""Regrade a single OpenRouter job offline, without reading credentials."""

import argparse
import json
import re
from pathlib import Path

from experiments.native import ROOT
from experiments.openrouter.profiles import CLAUDE, DEEPSEEK, GEMINI, GLM, KIMI, PROFILES, QWEN
from experiments.pilot.prepare import ORIGIN
from experiments.snapshots import for_task
from .check_t03_http import (
    archive_log, check_agent_requests, check_collection, log_lines, read_lines, single_trial, timestamp,
)
from .check_t03_job import TASK, check_artifacts, read_grade, read_json


def matches_prompt(message, prompt, profile, model):
    """Accept the plain task or Antigravity 1.6.4's single, fully bounded envelope."""
    if not isinstance(message, str):
        return False
    if message.strip() == prompt.strip():
        return True
    if profile != GEMINI:
        return False
    # Keep the task verbatim, including its final newline. Only the clock varies.
    prefix = f"<USER_REQUEST>\n{prompt}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nThe current local time is: "
    suffix = (
        ".\n</ADDITIONAL_METADATA>\n<USER_SETTINGS_CHANGE>\n"
        f"The user changed setting `Model Selection` from None to {model}. "
        "No need to comment on this change if the user doesn't ask about it. "
        "If reporting what model you are, please use a human readable name instead of the exact string.\n"
        "</USER_SETTINGS_CHANGE>"
    )
    return (message.startswith(prefix) and message.endswith(suffix)
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", message[len(prefix):-len(suffix)]) is not None)


def check_kimi_models(rows, models):
    """Kimi Code 2.9.1 records an env alias for usage and real IDs at turn end."""
    alias = "__kimi_env_model__"
    usage = [r for r in rows if r.get("type") == "usage.record"]
    end, = [r for r in rows if r.get("type") == "turn.ended"]
    steps = end.get("modelSteps", [])
    reply = end.get("replyModel")
    if any(r.get("model") == alias for r in usage):
        bound = [r.get("modelAlias") for r in rows if r.get("type") == "profile.bind"
                 and r.get("agentId") == "main"]
        if (bound != [alias] or end.get("reason") != "completed" or end.get("agentId") != "main"
                or not reply or not isinstance(steps, list) or len(steps) != len(usage)
                or any(r.get("agentId") != "main" for r in usage)):
            raise ValueError("incomplete Kimi model binding")
    # 'openai' here names the OpenAI-compatible client, not the upstream.
    if not isinstance(steps, list):
        raise ValueError("invalid Kimi model steps")
    reported = steps if reply is None else [*steps, reply]
    if any(not isinstance(m, dict) or m.get("provider") != "openai" or m.get("model") not in models
           for m in reported):
        raise ValueError("unexpected Kimi model or fallback")
    for row in rows:
        if row.get("type") == "usage.record" and row.get("model") == alias:
            continue
        if row.get("model") and row["model"] not in models:
            raise ValueError("unexpected Kimi model or fallback")


def native_tools(agent, profile, models, version, session, prompt):
    """Read independent native session and tool evidence without importing Harbor."""
    if profile == DEEPSEEK:
        # DSH's event log does not echo the instruction. Harbor adds it to the ATIF.
        rows = [json.loads(line) for line in log_lines(agent / "dsh-events.jsonl")
                if line.lstrip().startswith("{")]
        final, = [r for r in rows if r.get("type") == "final"]
        if ({r["sessionId"] for r in rows if r.get("sessionId")} != {session}
                or final["reason"]["kind"] != "completed"):
            raise ValueError("incomplete or mismatched DeepSeek session")
        calls = [(r.get("callId") or r.get("id"), r.get("tool") or r.get("name"))
                 for r in rows if r.get("type") == "tool_call"]
        results = [r.get("callId") or r.get("id") for r in rows if r.get("type") == "tool_result"]
    elif profile == KIMI:
        wire, = (agent / ".kimi-code").glob("sessions/*/session_*/agents/main/wire.jsonl")
        rows = read_lines(wire)
        users = ["".join(p.get("text", "") for p in r["input"]) for r in rows if r["type"] == "turn.prompt"]
        if (wire.parents[2].name != session or len(users) != 1 or users[0].strip() != prompt.strip()
                or not any(r["type"] == "turn.ended" for r in rows)):
            raise ValueError("incomplete or mismatched Kimi Code session")
        events = [r["event"] for r in rows if r["type"] == "context.append_loop_event"]
        calls = [(e["toolCallId"], e["name"]) for e in events if e["type"] == "tool.call"]
        results = [e["toolCallId"] for e in events if e["type"] == "tool.result"]
    elif profile == QWEN:
        native, = (agent / "qwen-sessions").glob("**/chats/*.jsonl")
        rows = read_lines(native)
        if ({r["sessionId"] for r in rows if r.get("sessionId")} != {session}
                or {r["version"] for r in rows if r.get("version")} != {version}):
            raise ValueError("mismatched Qwen Code session or version")
        users = ["\n".join(p["text"] for p in r["message"]["parts"] if p.get("text"))
                 for r in rows if r.get("type") == "user" and isinstance(r.get("message"), dict)]
        if len(users) != 1 or users[0].strip() != prompt.strip():
            raise ValueError("mismatched Qwen Code prompt")
        parts = [p for r in rows if isinstance(r.get("message"), dict) for p in r["message"].get("parts", [])]
        calls = [(p["functionCall"]["id"], p["functionCall"]["name"]) for p in parts if p.get("functionCall")]
        results = [p["functionResponse"]["id"] for p in parts if p.get("functionResponse")]
    elif profile == GLM:
        # Harbor tees both streams into this file. Only stdout JSON events
        # describe the session. V2 may omit the user turn or final step_finish.
        rows = [json.loads(line) for line in log_lines(agent / "opencode-v2.txt")
                if line.lstrip().startswith("{")]
        if (not rows or not session or session == "unknown"
                or any(r.get("sessionID") != session or r.get("type") == "error"
                       or r.get("part", {}).get("sessionID", session) != session for r in rows)):
            raise ValueError("failed or mismatched OpenCode V2 session")
        users = ["\n".join(p["text"] for p in r["parts"] if p.get("type") == "text" and p.get("text"))
                 for r in rows if r.get("type") == "user"]
        if users and (len(users) != 1 or users[0].strip() != prompt.strip()):
            raise ValueError("mismatched OpenCode V2 prompt")
        tools = [r["part"] for r in rows if r.get("type") == "tool_use"]
        calls = [(p.get("callID", p.get("id")), p["tool"]) for p in tools]
        results = [call_id for (call_id, _), part in zip(calls, tools) if call_id and part["type"] == "tool"
                   and (part["state"].get("output") is not None or part["state"].get("error") is not None)]
    else:
        raise ValueError("unsupported OpenRouter harness")
    if profile == KIMI:
        check_kimi_models(rows, models)
    elif any(r.get("model") and r["model"] not in models for r in rows):
        raise ValueError("unexpected native model or fallback")
    if sorted(results) != sorted(call_id for call_id, _ in calls):
        raise ValueError("incomplete native tool evidence")
    return calls


def check_session(agent, profile, model, version):
    trajectory = read_json(agent / "trajectory.json")
    info, steps = trajectory["agent"], trajectory["steps"]
    prompt = (TASK / "instruction.md").read_text(encoding="utf-8").replace("ehentai-toplist-archive.com", ORIGIN)
    models = {model, f"openrouter/{model}"}
    if (
        not trajectory["schema_version"].startswith("ATIF-v1.") or not trajectory["session_id"]
        # Harbor 0.32 registers qwen-coder but emits qwen-code in ATIF.
        or (info["name"], info["version"]) != ("qwen-code" if profile == QWEN else profile.harness, version)
        or info["model_name"] not in models
        or not any(s["source"] == "user" and matches_prompt(s["message"], prompt, profile, model) for s in steps)
        or not any(s["source"] == "agent" for s in steps)
        or any(s.get("model_name") and s["model_name"] not in models for s in steps)
    ):
        raise ValueError("unexpected ATIF identity, model or prompt")

    calls = [(c["tool_call_id"], c["function_name"]) for s in steps for c in s.get("tool_calls", [])]
    outputs = [o["source_call_id"] for s in steps for o in s.get("observation", {}).get("results", [])]
    ids = {call_id for call_id, _ in calls}
    if len(calls) != len(ids) or len(outputs) != len(calls) or ids != set(outputs):
        raise ValueError("incomplete or duplicated ATIF tool evidence")

    if profile == CLAUDE:
        rows = [json.loads(line) for line in log_lines(agent / "claude-code.txt") if line.startswith("{")]
        result, = [row for row in rows if row.get("type") == "result"]
        session = result["session_id"]
        if (result.get("is_error") is not False or result.get("subtype") != "success"
                or session != trajectory["session_id"] or Path(session).name != session):
            raise ValueError("Claude Code did not finish the recorded session")
        native = read_lines(agent / "sessions/projects/-app" / f"{session}.jsonl")
        messages = [r["message"] for r in native if r.get("type") == "assistant"]
        if (not messages or any(m["model"] not in models for m in messages)
                or any(model not in models for model in result.get("modelUsage") or {})):
            raise ValueError("unexpected Claude model or fallback")
        native_calls = [(b["id"], b["name"]) for m in messages if isinstance(m["content"], list)
                        for b in m["content"] if b["type"] == "tool_use"]
    elif profile == GEMINI:
        rows = read_lines(agent / "antigravity-stream.jsonl")
        result, = [row["result"] for row in rows if row.get("event") == "result"]
        session = result["conversation_id"]
        if not session or result["status"] != "SUCCESS" or trajectory["session_id"] != f"{agent.parent.name}__agent":
            raise ValueError("Antigravity CLI did not finish successfully")
        # Harbor uses its own session ID for agy. Bind the native transcript
        # to the stream via its conversation directory instead.
        transcripts = list((agent / "sessions/brain").glob("*/.system_generated/logs/transcript_full.jsonl"))
        native = agent / "antigravity-cli.trajectory.jsonl"
        if (len(transcripts) != 1 or transcripts[0].parents[2].name != session
                or transcripts[0].read_bytes() != native.read_bytes()):
            raise ValueError("Antigravity conversation mismatch")
        records = read_lines(native)
        users = [r["content"] for r in records if r.get("type", "").upper() == "USER_INPUT"]
        if len(users) != 1 or users != [s["message"] for s in steps if s["source"] == "user"]:
            raise ValueError("Antigravity native and ATIF prompts disagree")
        plans = {r["step_index"]: r for r in records if r.get("type", "").upper() == "PLANNER_RESPONSE"}
        if not plans:
            raise ValueError("missing Antigravity planner evidence")
        # Harbor fills ATIF's model_name from the Job. Check the CLI records as well.
        if (any(r["init"]["model"] != model for r in rows if r.get("event") == "init")
                or any("model" in plan and plan["model"] != model for plan in plans.values())):
            raise ValueError("unexpected Antigravity model or fallback")
        native_calls = [(f"antigravity-{idx}-{i}", c["name"]) for idx, plan in plans.items()
                        for i, c in enumerate(plan.get("tool_calls") or [])]
    else:
        session = trajectory["session_id"]
        native_calls = native_tools(agent, profile, models, version, session, prompt)
    if sorted(native_calls) != sorted(calls):
        raise ValueError("native tool calls disagree with ATIF")
    return {"session_id": session, "atif": trajectory["schema_version"], "tool_calls": len(calls)}


def check_job(job, profile=None):
    summary, trial, result = single_trial(job)
    info, config = result["agent_info"], result["config"]
    if profile is None:
        profile, = [p for p in PROFILES.values() if p.harness == info["name"]]
    lock, locked = read_json(job / "lock.json"), read_json(trial / "lock.json")
    # Historical checks use the saved pins, even if a checked-in Job has since changed.
    expected = locked["agent"]
    snapshot = for_task(config["task"]["path"], profile.destination.relative_to(ROOT).as_posix())
    profile.check_agent(expected)
    profile.check_agent(config["agent"])
    model = expected["model_name"].removeprefix("openrouter/")
    version = expected["kwargs"]["version"]
    if any(config["agent"].get(k) != v for k, v in expected.items()):
        raise ValueError("agent configuration differs from the trial lock")
    if (
        lock["trials"] != [locked] or lock["retry"]["max_retries"] or lock["n_concurrent_trials"] != 1
        or locked["task"]["path"] != config["task"]["path"] or locked["task"]["name"] != TASK.name
        or not re.fullmatch("sha256:[a-f0-9]{64}", locked["task"]["digest"])
        or (info["name"], info["version"]) != (profile.harness, version)
        or info["model_info"] != {"provider": "openrouter", "name": model}
        or result["exception_info"] is not None or result["verifier_environment_mode"] != "separate"
        or result["reward_valid"] is not True
    ):
        raise ValueError("unexpected OpenRouter trial or invalid reward")
    receipt = read_json(trial / "preflight.json")
    if (
        receipt["name"] != f"{trial.name}__env" or receipt["cli"] != f"{profile.executable} {version}"
        or not receipt["container"] or receipt["container"] != receipt["answer_container"]
        or receipt["inference"] != "loopback fixture" or receipt["model"] != model
        or receipt["protocol"] != profile.protocol or receipt["base_url"] != profile.base_url
        or receipt["tool"] != f"PASS: {model} -> curl -> file -> Python -> tool output"
    ):
        raise ValueError("invalid same-container preflight evidence")
    requests = archive_log(trial)
    instance = check_agent_requests(requests, snapshot.archive() if snapshot else None)
    check_collection(trial, result, requests)
    session = check_session(trial / "agent", profile, model, version)
    missing = not (trial / "artifacts/app/answer.json").exists()
    grade, diagnosis = check_artifacts(trial, missing_answer=missing, snapshot=snapshot)
    group = summary["stats"]["evals"][f"{profile.harness}__{model}__adhoc"]
    if (read_grade(trial / "verifier") != (grade, diagnosis)
            or result["verifier_result"]["rewards"] != grade
            or group["reward_stats"]["correct"] != {str(grade["correct"]): [trial.name]}):
        raise ValueError("local replay disagrees with the trial or job")
    execution = result["agent_execution"]
    duration = timestamp(execution["finished_at"]) - timestamp(execution["started_at"])
    usage = result["agent_result"]
    if any(used not in (model, expected["model_name"]) for used in usage.get("model_usage") or {}):
        raise ValueError("unexpected model in Harbor usage")
    return {
        "job_id": summary["id"], "trial_id": result["id"], "task_digest": locked["task"]["digest"],
        "provider": "openrouter", "model": model, "harness": profile.harness, "version": version,
        "archive": instance, "client_requests": len(requests) - 1, "agent_seconds": round(duration.total_seconds(), 3),
        "input_tokens": usage.get("n_input_tokens"), "cached_tokens": usage.get("n_cache_tokens"),
        "output_tokens": usage.get("n_output_tokens"), "estimated_usd": usage.get("cost_usd"),
        **session, **grade, "diagnosis": (diagnosis or {}).get("reason"),
        "path": "unknown" if len(requests) == 1 else "needs_review",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    try:
        print(json.dumps(check_job(parser.parse_args().job), indent=2))
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"OpenRouter evidence check failed: {exc}\n")
