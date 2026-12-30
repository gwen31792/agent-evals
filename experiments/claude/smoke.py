"""Claude Code arguments and loopback /api/v1/messages responses."""

import json

ENDPOINT = "/api/v1/messages"
CALL_ID = "toolu_probe"


def messages(turn, model, command):
    item = ({"type": "tool_use", "id": CALL_ID, "name": "Bash", "input": {"command": command}}
            if turn == 1 else {"type": "text", "text": "done"})
    message = {"id": f"msg_{turn}", "role": "assistant", "type": "message", "model": model,
               "content": [], "stop_reason": None, "stop_sequence": None,
               "usage": {"input_tokens": 8, "output_tokens": 1}}
    yield {"type": "message_start", "message": message}
    if turn == 1:
        block = item | {"input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(item["input"])}
    else:
        block = item | {"text": ""}
        delta = {"type": "text_delta", "text": "done"}
    yield {"type": "content_block_start", "index": 0, "content_block": block}
    yield {"type": "content_block_delta", "index": 0, "delta": delta}
    yield {"type": "content_block_stop", "index": 0}
    yield {"type": "message_delta", "delta": {"stop_reason": "tool_use" if turn == 1 else "end_turn",
                                             "stop_sequence": None}, "usage": {"output_tokens": 4}}
    yield {"type": "message_stop"}


def respond(out, turn, model, command):
    for event in messages(turn, model, command):
        out.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


def configure(cli, server, home, base, env, prompt):
    model = server.model
    env.update(ANTHROPIC_AUTH_TOKEN=server.token, ANTHROPIC_API_KEY="", ANTHROPIC_BASE_URL=base,
               ANTHROPIC_MODEL=model, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", IS_SANDBOX="1",
               CLAUDE_CONFIG_DIR=str(home / ".claude"))
    for tier in ("OPUS", "SONNET", "HAIKU", "FABLE"):
        env[f"ANTHROPIC_DEFAULT_{tier}_MODEL"] = model
    args = [cli, "--verbose", "--output-format=stream-json", "--disallowedTools", "WebSearch,WebFetch",
            "--permission-mode=bypassPermissions", "--print"]
    return args, prompt
