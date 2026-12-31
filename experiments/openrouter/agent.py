"""Keep Harbor's native installers, agent loops and ATIF converters."""

import asyncio
import json
import os
import shlex
import time
import uuid
from pathlib import Path

from harbor.models.task.config import NetworkPolicy

from experiments import native
from .config import HOST, PLACEHOLDER


def policy():
    return NetworkPolicy(network_mode="allowlist", allowed_hosts=native.allowed_hosts(HOST))


async def execute(environment, command, timeout=20):
    result = await environment.exec(command=command, user="agent", timeout_sec=timeout)
    if result.return_code != 0:
        raise RuntimeError(f"preflight failed (exit {result.return_code}): {result.stderr or result.stdout}")
    return (result.stdout or "").strip()


async def identity(environment):
    if environment.network_policy != policy():
        raise RuntimeError("unexpected production egress policy")
    return await execute(environment, """
        test "$PWD" = /app && test -z "$(ls -A /app)" &&
        test -z "$OPENAI_API_KEY$OPENROUTER_API_KEY$ANTHROPIC_API_KEY$ANTHROPIC_AUTH_TOKEN" &&
        test -z "$GEMINI_API_KEY$GOOGLE_API_KEY$AGY_LLM_GATEWAY_API_KEY" &&
        test -z "$DSH_HARBOR_API_KEY$DEEPSEEK_API_KEY$KIMI_MODEL_API_KEY$QWEN_API_KEY$OPENCODE_API_KEY" &&
        readlink /proc/self/ns/mnt
    """)


class CheckedRouter:
    _checked = None
    _token_path = None

    def check_route(self):
        p = self.profile
        expected = p.load_job()["agents"][0]
        connection = self.model_connection
        if (
            self.name() != p.harness or self.options.version != expected["kwargs"]["version"]
            or self.options.skip_install or self.model_name != expected["model_name"]
            or connection.provider != "openrouter" or connection.model_id != self.model_name.removeprefix("openrouter/")
            or connection.execution_base_url != p.base_url
            or connection.model_api_format != p.protocol or connection.api_key != PLACEHOLDER
            or connection.api_key_destination_name != p.token_env
            or self._extra_env != expected.get("env", {})
            or (p.disable_web and not self.options.disable_web_search)
            or (p.executable == "claude" and self.options.fallback_model)
        ):
            raise RuntimeError("unexpected harness, model, gateway or authentication settings")
        return connection.model_id

    def probe_config(self):
        return None

    async def setup(self, environment):
        self._checked = None
        model = self.check_route()
        p = self.profile
        started = time.monotonic()
        await super().setup(environment)
        installed = time.monotonic()
        await environment.set_network_policy(policy())
        container = await identity(environment)
        version = self.parse_version(await execute(environment, self.get_version_command()))
        if not container or version != self.options.version:
            raise RuntimeError("missing container identity or wrong installed CLI version")
        # The isolated Python interpreter cannot import the host checkout.
        # Send only the common loopback server and the selected CLI's fixture.
        script = Path(__file__).with_name("smoke.py").read_text(encoding="utf-8")
        fixture = p.here / "smoke.py" if p.executable in ("claude", "agy") else Path(__file__).with_name("chat.py")
        script += "\n" + fixture.read_text(encoding="utf-8")
        script += f"\nPROBE_CONFIG = {self.probe_config()!r}\n"
        script += "\nmain(*sys.argv[1:], ENDPOINT, CALL_ID, respond, configure)\n"
        command = shlex.join(["python3", "-I", "-c", script, p.executable, model])
        if p.executable in ("dsh", "qwen", "kimi"):
            command = '. "$HOME/.nvm/nvm.sh" && export PATH="$HOME/.local/bin:$PATH" && ' + command
        output = await execute(environment, command, 90)
        if output != f"PASS: {model} -> curl -> file -> Python -> tool output":
            raise RuntimeError("native tool probe did not confirm delivery")
        report = {
            "name": environment.session_id, "container": container, "cli": f"{p.executable} {version}",
            "setup_seconds": round(installed - started, 3),
            "probe_seconds": round(time.monotonic() - installed, 3),
            "inference": "loopback fixture", "model": model, "protocol": p.protocol, "tool": output,
        }
        self._report = environment.trial_paths.trial_dir / "preflight.json"
        self._report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        self._checked = (environment, container)

    async def exec_as_agent(self, environment, command, env=None, **kwargs):
        # Harbor's Docker backend passes env through "docker exec -e KEY=value".
        # Only a placeholder may reach it. Read the real token inside the sandbox.
        name = self.profile.token_env
        if env and name in env:
            if env[name] != PLACEHOLDER or not self._token_path:
                raise RuntimeError("unexpected credential injection")
            command = f'{name}=$(cat {self._token_path}) || exit 1; export {name}; ' + command
        return await super().exec_as_agent(environment, command, env=env, **kwargs)

    async def run(self, instruction, environment, context):
        checked, self._checked = self._checked, None
        if not checked or checked[0] is not environment or await identity(environment) != checked[1]:
            raise RuntimeError("a successful preflight in this container is required")
        self.check_route()
        if os.environ.get("T03_LIVE") != self.profile.executable:
            raise RuntimeError("use experiments.run with an explicit --run")
        report = json.loads(self._report.read_bytes())
        report.update(answer_container=checked[1], base_url=self.profile.base_url)
        self._report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        path = Path(os.environ["T03_AUTH_PATH"])
        key = native.local_key("OPENROUTER_API_KEY")
        if os.environ.get("T03_MEASURE_USAGE") == "1":
            from .usage import begin

            await asyncio.to_thread(begin, path.with_name("usage"), key)
        with path.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(key.encode("ascii"))
        remote = f"/tmp/t03-token-{uuid.uuid4().hex}"
        await environment.upload_file(path, remote)
        try:
            await self.exec_as_root(environment, f"chmod 600 {remote} && chown agent {remote}")
            self._token_path = remote
            await super().run(instruction=instruction, environment=environment, context=context)
        finally:
            self._token_path = None
            await self.exec_as_root(environment, f"rm -f {remote}")
