"""Antigravity CLI arguments and loopback /api/v1/chat/completions responses."""

import json

ENDPOINT = "/api/v1/chat/completions"
CALL_ID = "call_probe"


def completions(turn, model, command):
    args = {"CommandLine": command, "toolSummary": "Check terminal", "WaitMsBeforeAsync": 3000}
    call = {"index": 0, "id": CALL_ID, "type": "function",
            "function": {"name": "run_command", "arguments": json.dumps(args)}}
    chunk = {"id": f"chatcmpl-{turn}", "object": "chat.completion.chunk", "model": model, "created": 1}
    delta = {"tool_calls": [call]} if turn == 1 else {"content": "done"}
    yield chunk | {"choices": [{"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None}]}
    yield chunk | {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if turn == 1 else "stop"}],
                   "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12}}


def respond(out, turn, model, command):
    for event in completions(turn, model, command):
        out.write(f"data: {json.dumps(event)}\n\n".encode())
    out.write(b"data: [DONE]\n\n")


def configure(cli, server, home, base, env, prompt):
    model = server.model
    settings = home / ".gemini/antigravity-cli/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"modelProvider": "gateway", "allowNonWorkspaceAccess": True}))
    env.update(AGY_LLM_GATEWAY_API_KEY=server.token, AGY_LLM_GATEWAY_URL=base + "/v1",
               AGY_LLM_GATEWAY_WIRE_PROTOCOL="openai", AGY_CLI_DISABLE_AUTO_UPDATE="true",
               GEMINI_CLI_TRUST_WORKSPACE="true")
    for tier in ("MODELS", "TIER_PRO", "TIER_FLASH", "TIER_FLASH_LITE"):
        env[f"AGY_LLM_GATEWAY_{tier}"] = model
    args = [cli, "--dangerously-skip-permissions", "--print-timeout", "45s", "--output-format",
            "stream-json", "--add-dir", server.work, "--model", model, "--prompt", prompt]
    return args, ""
