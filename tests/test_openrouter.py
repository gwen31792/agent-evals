"""Native harness routing and isolation. All keys, CLI results and network calls are simulated."""

import importlib.util
import json
import os
import shlex
import subprocess
import tomllib
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from analysis.check_t03_job import read_json
from experiments import native, run
from experiments.codex import prepare as codex_task
from experiments.openrouter import chat, smoke
from experiments.openrouter.config import Harness, PLACEHOLDER
from experiments.openrouter.profiles import CLAUDE, DEEPSEEK, GEMINI, GLM, KIMI, OPEN_WEIGHTS, PROFILES, QWEN

HAS_YAML = importlib.util.find_spec("yaml") is not None


class ChatProbeTests(unittest.TestCase):
    def setUp(self):
        self.server = SimpleNamespace(endpoint=chat.ENDPOINT, executable="qwen", token="stub", model="demo",
                                      marker=b"proof-text", call_id=chat.CALL_ID, server_port=8888,
                                      respond=chat.respond, lock=Lock(), routes=[], delivered=False, invalid=False)
        self.output = {"role": "tool", "tool_call_id": chat.CALL_ID, "content": "proof-text"}

    def post(self, *, messages=(), stream=True, model="demo", token="stub", tools=True):
        tool = {"name": "run_shell_command", "parameters": {"properties": {"command": {}}}}
        body = json.dumps({"model": model, "stream": stream, "messages": messages,
                           "tools": [{"type": "function", "function": tool}] if tools else []}).encode()
        request = SimpleNamespace(server=self.server, path=chat.ENDPOINT, rfile=BytesIO(body), wfile=BytesIO(),
                                  headers={"Content-Length": len(body), "Authorization": f"Bearer {token}"},
                                  send_response=lambda *_: None, send_header=lambda *_: None,
                                  end_headers=lambda: None, send_error=lambda *_: None)
        smoke.Stub.do_POST(request)
        return request.wfile.getvalue()

    def test_opencode_title_request_cannot_replace_the_tool_result(self):
        self.server.executable = "opencode"
        title = {"messages": [{"role": "system", "content": "You are a title generator."}], "tools": False}
        for index in range(3):
            with self.subTest(title_position=index):
                self.server.routes.clear()
                self.server.delivered = self.server.invalid = False
                requests = [{}, {"messages": [self.output]}]
                requests.insert(index, title)
                for data in requests:
                    previous = self.server.delivered
                    response = self.post(**data)
                    if data is title:
                        self.assertNotIn(b"tool_calls", response)
                        self.assertEqual(self.server.delivered, previous)
                self.assertTrue(self.server.delivered)
                self.assertFalse(self.server.invalid)
                self.post(**title)
                self.assertTrue(self.server.invalid)
        for override in ({"model": "wrong"}, {"token": "wrong"}):
            self.server.routes.clear()
            self.server.invalid = False
            self.post(**(title | override))
            self.assertTrue(self.server.invalid)

    def test_qwen_optional_request_only_after_real_tool_return(self):
        self.assertIn(b"run_shell_command", self.post())
        self.post(messages=[self.output])
        self.assertTrue(self.server.delivered)
        self.assertEqual(json.loads(self.post(stream=False))["model"], "demo")
        self.assertFalse(self.server.invalid)
        self.post(stream=False)
        self.assertTrue(self.server.invalid)

    def test_bad_tool_call_id_or_role_cannot_confirm_delivery(self):
        for change in ({"role": "assistant"}, {"tool_call_id": "wrong"}, {"content": "wrong"}):
            self.server.routes.clear()
            self.post()
            self.post(messages=[self.output | change])
            self.assertFalse(self.server.delivered)

    def test_auxiliary_request_checks_the_same_credentials_and_model(self):
        for changed in ({"token": "wrong"}, {"model": "other"}, {"stream": True}):
            self.server.routes.clear()
            self.server.invalid = False
            self.post()
            self.post(messages=[self.output])
            self.post(**({"stream": False} | changed))
            self.assertTrue(self.server.invalid)


class MatrixTests(unittest.TestCase):
    @unittest.skipUnless(HAS_YAML, "requires the optional Harbor installation")
    def test_native_directories_and_pinned_jobs(self):
        for name, model, version in (
            ("claude", "anthropic/claude-opus-5.6", "2.1.358"),
            ("gemini", "google/gemini-4-neon", "1.6.4"),
            ("deepseek", "deepseek/deepseek-v4.1-flash-1214", "0.4.0-rc.2"),
            ("kimi", "moonshotai/kimi-k3.1-pro", "2.9.1"),
            ("qwen", "qwen/qwen4-35b-a3b", "0.35.0"),
            ("glm", "z-ai/glm-5.4", "2.7.0"),
        ):
            profile = PROFILES[name]
            self.assertEqual(profile.here, codex_task.HERE.parent / name)
            for filename in ("agent.py", "job.yaml"):
                self.assertTrue((profile.here / filename).is_file(), filename)
            job = profile.load_job()
            self.assertEqual(job["tasks"], [{"path": f"private/preflight/{name}/t03-zh-p0"}])
            agent, = job["agents"]
            self.assertEqual(agent["model_name"], f"openrouter/{model}")
            self.assertEqual(agent["kwargs"]["version"], version)
            self.assertEqual(agent["import_path"], f"experiments.{name}.agent:{profile.adapter}")
            self.assertNotIn(PLACEHOLDER, profile.job_path.read_text())

    @unittest.skipUnless(HAS_YAML, "requires the optional Harbor installation")
    def test_static_jobs_reject_cross_wiring_extra_trials_and_route_overrides(self):
        for profile in PROFILES.values():
            other = GEMINI if profile == CLAUDE else CLAUDE
            job, wrong = profile.load_job(), other.load_job()
            agent, = job["agents"]
            for change in ({"agents": wrong["agents"]}, {"tasks": wrong["tasks"]},
                           {"n_samples": 2}, {"agents": [agent, agent]}, {"retry": {"max_retries": 1}},
                           {"agents": [agent | {"base_url": "https://wrong.invalid"}]},
                           {"agents": [agent | {"model_name": "openai/gpt-6.3-astra"}]},
                           {"agents": [agent | {"model_api_key_name": "OPENAI_API_KEY"}]},
                           {"agents": [agent | {"env": {"OPENROUTER_API_KEY": "unexpected"}}]},
                           {"agents": [agent | {"kwargs": agent["kwargs"] | {"api_key": "override"}}]},
                           {"agents": [agent | {"kwargs": agent["kwargs"] | {"skip_install": True}}]},
                           {"agents": [agent | {"kwargs": agent["kwargs"] | {"version": "latest"}}]}):
                with self.subTest(profile=profile.harness, change=change), self.assertRaises(ValueError):
                    profile.check_scope(job | change)

    def test_same_task_with_only_the_inference_host_changed(self):
        with TemporaryDirectory() as temp:
            direct = Path(temp) / "direct"
            codex_task.prepare(direct)
            for name, profile in PROFILES.items():
                prepare = run.AGENTS[name].prepare
                routed = Path(temp) / name
                self.assertEqual(profile.destination, native.ROOT / "private/preflight" / name / "t03-zh-p0")
                self.assertEqual(prepare(routed), routed)
                self.assertEqual(prepare(routed), routed)
                for path in direct.rglob("*"):
                    if path.is_file():
                        actual = routed / path.relative_to(direct)
                        self.assertEqual(actual.read_bytes(), path.read_bytes().replace(b"api.openai.com", b"openrouter.ai"))
                config = tomllib.loads((routed / "task.toml").read_text())
                self.assertEqual(config["agent"]["allowed_hosts"], ["ehentai-toplist-archive.com"])
                self.assertEqual(config["verifier"]["environment"]["network_mode"], "no-network")
                (routed / "instruction.md").write_text("changed")
                with self.assertRaisesRegex(ValueError, "previous task"):
                    prepare(routed)

    def test_all_seven_dry_runs_but_no_implicit_paid_batch(self):
        with patch.object(run, "run", return_value=0) as launch, patch("builtins.print"), patch("sys.stderr"):
            for mode in ("--run", "--smoke"):
                with self.assertRaises(SystemExit):
                    run.main([mode])
            launch.assert_not_called()
            self.assertEqual(run.main(["--dry-run"]), 0)
            self.assertEqual(launch.call_args_list, [
                call(name, live=False, smoke_only=False, task="t03")
                for name in ("codex", "claude", "gemini", "deepseek", "kimi", "qwen", "glm")
            ])
        with patch.object(run.codex, "run", return_value=0) as direct:
            run.run("codex", live=True)
            direct.assert_called_once_with(live=True, smoke_only=False, task="t03")

    @unittest.skipUnless(importlib.util.find_spec("dotenv"), "requires the optional Harbor installation")
    def test_only_requested_key_from_private_file(self):
        with TemporaryDirectory() as directory, patch.object(native, "ROOT", Path(directory)):
            path = Path(directory) / ".env"
            path.write_text("OPENAI_API_KEY=direct\nOPENROUTER_API_KEY=routed\n")
            path.chmod(0o600)
            self.assertEqual(native.local_key("OPENAI_API_KEY"), "direct")
            self.assertEqual(native.local_key("OPENROUTER_API_KEY"), "routed")
            path.write_text("OPENAI_API_KEY=direct\n")
            with self.assertRaisesRegex(ValueError, "OPENROUTER_API_KEY"):
                native.local_key("OPENROUTER_API_KEY")
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "private"):
                native.local_key("OPENAI_API_KEY")

    @unittest.skipUnless(HAS_YAML, "requires the optional Harbor installation")
    def test_single_job_cannot_inherit_personal_credentials_or_overrides(self):
        ambient = {"OPENAI_API_KEY": "private", "OPENROUTER_API_KEY": "private", "AGY_ADC_AUTH": "true",
                   "CLAUDE_CODE_OAUTH_TOKEN": "private", "OPENROUTER_BASE_URL": "https://wrong.invalid",
                   "ANTHROPIC_BASE_URL": "https://wrong.invalid", "GOOGLE_API_KEY": "private", "T03_LIVE": "agy"}
        for name, profile in PROFILES.items():
            def launch(command, *, env, **kwargs):
                self.assertEqual(env["OPENROUTER_API_KEY"], PLACEHOLDER)
                self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")
                self.assertFalse((ambient.keys() - {"OPENROUTER_API_KEY", "T03_LIVE"}) & env.keys())
                if "--config" in command:
                    path = command[command.index("--config") + 1]
                    self.assertEqual(path, Path("experiments") / name / "job.yaml")
                    self.assertEqual(kwargs["cwd"] / path, profile.job_path)
                    config = profile.load_job()
                    self.assertEqual((config["n_samples"], config["n_concurrent_trials"]), (1, 1))
                    self.assertEqual(config["retry"]["max_retries"], 0)
                    self.assertEqual(len(config["tasks"]), 1)
                    self.assertEqual(len(config["agents"]), 1)
                if "T03_LIVE" in env:
                    self.assertEqual(env["T03_LIVE"], profile.executable)
                    self.assertFalse(Path(env["T03_AUTH_PATH"]).exists())
                    self.assertNotIn("--dry-run", command)
                    return SimpleNamespace(returncode=1)
                self.assertNotIn("T03_AUTH_PATH", env)
                self.assertTrue("--dry-run" in command or command[-2:] == ["experiments.openrouter.preflight", name])
                return SimpleNamespace(returncode=0)

            with (self.subTest(name=name), patch.dict(os.environ, ambient), patch.object(native, "live_task", return_value=("test", None)),
                  patch.object(native, "validate_plan", return_value=0),
                  patch("builtins.print"), patch.object(native, "local_key") as key,
                  patch.object(subprocess, "run", side_effect=launch) as start):
                self.assertEqual(run.run(name), 0)
                self.assertEqual(run.run(name, smoke_only=True), 0)
                with self.assertRaisesRegex(RuntimeError, "before key injection"):
                    run.run(name, live=True)
                self.assertEqual(start.call_count, 2)
                key.assert_not_called()


@unittest.skipUnless(importlib.util.find_spec("harbor"), "requires the optional Harbor installation")
class NativeAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, native.harbor_env() | {"OPENROUTER_API_KEY": PLACEHOLDER},
                                     clear=True))
        from harbor.agents.installed.antigravity_cli import AntigravityCli
        from harbor.agents.installed.claude_code import ClaudeCode
        from harbor.agents.installed.base import BaseInstalledAgent
        from experiments.openrouter.agent import policy

        self.enterContext(patch.object(ClaudeCode, "setup", new_callable=AsyncMock))
        self.enterContext(patch.object(AntigravityCli, "setup", new_callable=AsyncMock))
        self.enterContext(patch.object(BaseInstalledAgent, "setup", new_callable=AsyncMock))
        self.env = SimpleNamespace(
            network_policy=policy(), session_id="trial__env", default_user="agent",
            trial_paths=SimpleNamespace(trial_dir=self.root), set_network_policy=AsyncMock(),
            exec=AsyncMock(side_effect=self.execute), upload_file=AsyncMock(side_effect=self.upload),
        )
        self.container = "mnt:[1]"
        self.delivered = True
        self.key = self.enterContext(patch.object(native, "local_key", return_value="private-fixture-only"))
        self.token = self.root / "token"
        self.commands = []
        self.uploads = {}

    def agent(self, profile):
        from harbor.agents.factory import AgentFactory
        from harbor.models.job.config import JobConfig

        self.profile = profile
        os.environ.update(T03_LIVE=profile.executable, T03_AUTH_PATH=str(self.token))
        config = JobConfig.model_validate(profile.load_job())
        self.version = config.agents[0].kwargs["version"]
        self.model = config.agents[0].model_name.removeprefix("openrouter/")
        agent = AgentFactory.create_agent_from_config(config.agents[0], logs_dir=self.root)
        if profile == GLM:
            # setup() is mocked here, including Harbor's configure() discovery.
            agent._binary_path = "/opt/test/opencode"
        return agent

    def execute(self, *, command, env=None, **kwargs):
        if "readlink /proc/self/ns/mnt" in command:
            self.key.assert_not_called()
            value = self.container
        elif command.endswith("--version"):
            value = self.version
        elif "python3 -I -c" in command and "main(*sys.argv" in command:
            script, executable, model = shlex.split(command)[-3:]
            self.assertEqual((executable, model), (self.profile.executable, self.model))
            compile(script, "smoke.py", "exec")
            fixture = (native.ROOT / "experiments/openrouter/chat.py" if self.profile in OPEN_WEIGHTS.values()
                       else self.profile.here / "smoke.py")
            self.assertIn(fixture.read_text(), script)
            value = f"PASS: {self.model} -> curl -> file -> Python -> tool output" if self.delivered else ""
        else:
            self.commands.append((command, env or {}))
            value = self.model + "\tfixture" if "agy models" in command else ""
        return SimpleNamespace(return_code=0, stdout=value, stderr="")

    def upload(self, path, remote):
        self.uploads[Path(remote).name] = path.read_text()
        if str(remote).startswith("/tmp/t03-token-"):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.read_text(), "private-fixture-only")

    async def run_native(self, profile):
        agent = self.agent(profile)
        await agent.setup(self.env)
        self.key.assert_not_called()
        await agent.run("T03 fixture", self.env, None)
        self.key.assert_called_once_with("OPENROUTER_API_KEY")
        self.assertNotIn("private-fixture-only", repr(self.commands))
        self.assertIn("rm -f /tmp/t03-token-", self.commands[-1][0])
        receipt = read_json(self.root / "preflight.json")
        self.assertEqual(receipt["answer_container"], self.container)
        self.assertEqual(receipt["base_url"], profile.base_url)
        with self.assertRaisesRegex(RuntimeError, "preflight"):
            await agent.run("again", self.env, None)
        command, env = next((c, e) for c, e in self.commands if profile.token_env in e
                            and (profile in OPEN_WEIGHTS.values() or "stream-json" in c)
                            and (profile != GLM or "run --standalone" in c))
        self.assertEqual(env[profile.token_env], PLACEHOLDER)
        self.assertIn(f"{profile.token_env}=$(cat /tmp/t03-token-", command)
        return command, env

    async def test_deepseek_uses_native_headless_patch(self):
        command, env = await self.run_native(DEEPSEEK)
        self.assertIn("dsh --profile headless", command)
        patch_text = self.uploads["dsh-harbor-patch.yml"]
        for value in [self.model, DEEPSEEK.base_url, DEEPSEEK.token_env, "tool-web"]:
            self.assertIn(value, patch_text)
        self.assertNotIn("private-fixture-only", patch_text)
        self.assertNotIn("DEEPSEEK_API_KEY", env)

    async def test_kimi_uses_openai_client(self):
        command, env = await self.run_native(KIMI)
        self.assertIn("kimi --prompt", command)
        self.assertEqual((env["KIMI_MODEL_NAME"], env["KIMI_MODEL_BASE_URL"], env["KIMI_MODEL_PROVIDER_TYPE"]),
                         (self.model, KIMI.base_url, "openai"))

    async def test_optional_measurement_only_after_preflight_and_before_upload(self):
        os.environ["T03_MEASURE_USAGE"] = "1"
        agent = self.agent(KIMI)
        with patch("experiments.openrouter.usage.begin", side_effect=RuntimeError("unavailable")) as begin:
            await agent.setup(self.env)
            begin.assert_not_called()
            self.key.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                await agent.run("T03 fixture", self.env, None)
            begin.assert_called_once_with(self.root / "usage", "private-fixture-only")
            self.assertFalse(self.token.exists())
            self.env.upload_file.assert_not_called()

    async def test_qwen_uses_openai_client(self):
        command, env = await self.run_native(QWEN)
        self.assertIn("qwen --yolo --auth-type openai", command)
        self.assertEqual((env["OPENAI_MODEL"], env["OPENAI_BASE_URL"]), (self.model, QWEN.base_url))

    async def test_only_glm_uses_opencode_v2_with_openrouter(self):
        from harbor.agents.installed.opencode_v2 import OpenCodeV2

        self.assertEqual([key for key, p in PROFILES.items() if p.harness == "opencode-v2"], ["glm"])
        self.assertIsInstance(self.agent(GLM), OpenCodeV2)
        command, env = await self.run_native(GLM)
        self.assertIn("run --standalone --model=openrouter/z-ai/glm-5.4 --format=json", command)
        self.assertIn("/logs/agent/opencode-v2.txt", command)
        instruction, = [v for k, v in self.uploads.items() if k.startswith("opencode-v2-instruction-")]
        self.assertEqual(instruction, "T03 fixture")
        self.assertEqual(env["OPENAI_API_KEY"], PLACEHOLDER)
        self.assertNotIn("OPENROUTER_API_KEY", env)
        config = self.agent(GLM).probe_config()["config"]
        self.assertTrue(any(json.dumps(config, indent=2) in c for c, _ in self.commands))
        self.assertEqual(set(config["providers"]), {"openrouter"})
        provider = config["providers"]["openrouter"]
        self.assertEqual(set(provider["models"]), {self.model})
        self.assertEqual(provider["settings"], {"baseURL": GLM.base_url, "apiKey": "{env:OPENAI_API_KEY}"})
        for item in config["agents"].values():
            self.assertEqual(item["model"], {"providerID": "openrouter", "model": self.model})
        self.assertEqual([rule["resource"] for rule in config["policies"] if rule["action"] == "tool.use"
                          and rule["effect"] == "deny"], ["websearch:*", "webfetch:*"])

    async def test_glm_probe_uses_discovered_binary_and_only_the_loopback_endpoint(self):
        agent = self.agent(GLM)
        cfg = agent.probe_config()
        server = SimpleNamespace(executable="opencode", model=self.model, token="stub")
        env = {}
        with patch.object(chat, "PROBE_CONFIG", cfg, create=True):
            args, text = chat.configure("unused", server, self.root, "http://127.0.0.1:54321/api", env, "test")
        self.assertEqual(args[:3], [agent._binary_path, "run", "--standalone"])
        self.assertIn("--model=openrouter/z-ai/glm-5.4", args)
        self.assertEqual(text, "test")
        self.assertEqual(env["OPENAI_API_KEY"], "stub")
        config = read_json(Path(env["XDG_CONFIG_HOME"]) / "opencode/opencode.json")
        self.assertNotIn(GLM.base_url, json.dumps(config))
        self.assertEqual(config["providers"]["openrouter"]["settings"]["baseURL"], "http://127.0.0.1:54321/api/v1")
        self.assertEqual(agent.probe_config()["config"]["providers"]["openrouter"]["settings"]["baseURL"],
                         GLM.base_url)
        self.key.assert_not_called()

    async def test_real_claude_command_and_tier_aliases(self):
        command, env = await self.run_native(CLAUDE)
        self.assertIn("claude --verbose", command)
        self.assertIn("--disallowedTools WebSearch,WebFetch", command)
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://openrouter.ai/api")
        self.assertFalse(env.get("ANTHROPIC_API_KEY"))
        for field in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                      "ANTHROPIC_DEFAULT_SONNET_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL"):
            self.assertEqual(env[field], "anthropic/claude-opus-5.6")

    async def test_real_antigravity_command_and_gateway_tiers(self):
        command, env = await self.run_native(GEMINI)
        self.assertIn("bin/agy ", command)
        self.assertIn("--model google/gemini-4-neon", command)
        self.assertTrue(any('"modelProvider": "gateway"' in c for c, _ in self.commands))
        self.assertEqual(env["AGY_LLM_GATEWAY_URL"], "https://openrouter.ai/api/v1")
        self.assertEqual(env["AGY_LLM_GATEWAY_WIRE_PROTOCOL"], "openai")
        for field in ("MODELS", "TIER_PRO", "TIER_FLASH", "TIER_FLASH_LITE"):
            self.assertEqual(env[f"AGY_LLM_GATEWAY_{field}"], "google/gemini-4-neon")
        self.assertNotIn("GEMINI_API_KEY", env)

    async def test_probe_failure_and_changed_container_block_secrets(self):
        agent = self.agent(CLAUDE)
        self.delivered = False
        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            await agent.setup(self.env)
        with self.assertRaisesRegex(RuntimeError, "preflight"):
            await agent.run("task", self.env, None)
        self.delivered = True
        await agent.setup(self.env)
        self.container = "mnt:[2]"
        with self.assertRaisesRegex(RuntimeError, "preflight"):
            await agent.run("task", self.env, None)
        self.key.assert_not_called()
        self.env.upload_file.assert_not_called()

    async def test_wrong_route_or_changed_network_never_reads_key(self):
        agent = self.agent(GEMINI)
        agent._base_url = "https://wrong.invalid"
        with self.assertRaisesRegex(RuntimeError, "gateway"):
            await agent.setup(self.env)
        agent = self.agent(GEMINI)
        await agent.setup(self.env)
        self.env.network_policy = None
        with self.assertRaisesRegex(RuntimeError, "egress"):
            await agent.run("task", self.env, None)
        self.key.assert_not_called()
