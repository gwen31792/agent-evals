"""Chat Completions tool probe, appended to smoke.py in an isolated interpreter."""

import json

ENDPOINT = "/api/v1/chat/completions"
CALL_ID = "call_probe"


def respond(out, turn, model, command, tools):
    # Use the shell schema actually advertised by this CLI.
    functions = {t["function"]["name"]: t["function"] for t in tools if t.get("type") == "function"}
    delta = {"content": "done"}
    if turn == 1:
        name = next((n for n in functions if n.lower() in
                     {"bash", "shell", "run_shell_command", "exec_command", "terminal"}), None)
        if not name:
            raise ValueError(f"no terminal tool in {list(functions)}")
        fields = functions[name]["parameters"]["properties"]
        arg = "command" if "command" in fields else "cmd"
        args = {arg: command}
        if "description" in fields:
            args["description"] = "Check terminal"
        delta = {"tool_calls": [{"index": 0, "id": CALL_ID, "type": "function",
                                 "function": {"name": name, "arguments": json.dumps(args)}}]}
    chunk = {"id": f"chatcmpl-{turn}", "object": "chat.completion.chunk", "model": model, "created": 1}
    for event in (
        {"choices": [{"index": 0, "delta": {"role": "assistant", **delta}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if turn == 1 else "stop"}],
         "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12}},
    ):
        out.write(f"data: {json.dumps(chunk | event)}\n\n".encode())
    out.write(b"data: [DONE]\n\n")


def configure(cli, server, home, base, env, prompt):
    endpoint, model, token = base + "/v1", server.model, server.token
    if server.executable == "kimi":
        env.update(KIMI_MODEL_BASE_URL=endpoint, KIMI_MODEL_NAME=model, KIMI_MODEL_API_KEY=token,
                   KIMI_MODEL_PROVIDER_TYPE="openai", KIMI_CODE_HOME=str(home / ".kimi-code"),
                   KIMI_DISABLE_TELEMETRY="true", KIMI_CODE_NO_AUTO_UPDATE="true")
        return [cli, "--prompt", prompt, "--output-format", "stream-json"], ""
    if server.executable == "qwen":
        return [cli, "--yolo", "--auth-type", "openai", "--model", model, "--openai-api-key", token,
                "--openai-base-url", endpoint, "--chat-recording", "--prompt", prompt], ""

    # Use Harbor's provider settings, replacing only the gateway for the probe.
    url = "https://openrouter.ai/api/v1"
    if server.executable == "opencode":
        config = PROBE_CONFIG["config"]
        provider = config["providers"]["openrouter"]
        if (set(provider["models"]) != {model} or provider["settings"]["baseURL"] != url
                or provider["settings"]["apiKey"] != "{env:OPENAI_API_KEY}"):
            raise ValueError("unexpected OpenCode provider configuration")
        provider["settings"]["baseURL"] = endpoint
        path = home / "xdg-config/opencode/opencode.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(config))
        env.update(OPENAI_API_KEY=token, OPENCODE_FAKE_VCS="git", XDG_CONFIG_HOME=str(home / "xdg-config"),
                   XDG_DATA_HOME=str(home / "xdg-data"), XDG_STATE_HOME=str(home / "xdg-state"))
        return [PROBE_CONFIG["cli"], "run", "--standalone", f"--model=openrouter/{model}",
                "--format=json", "--thinking", "--auto"], prompt
    if server.executable == "dsh":
        if PROBE_CONFIG.count(url) != 1 or model not in PROBE_CONFIG:
            raise ValueError("unexpected provider configuration")
        patch = home / "patch.yml"
        patch.write_text(PROBE_CONFIG.replace(url, endpoint))
        env.update(DSH_HOME=str(home / ".dsh"), DSH_HARBOR_API_KEY=token, DSH_PERMISSION_MODE="danger-full-access")
        return [cli, "--profile", "headless", "--patch", patch, "--json", "--permission-mode",
                "danger-full-access", "--approval-policy", "never", "-"], prompt
    raise ValueError("unexpected CLI")
