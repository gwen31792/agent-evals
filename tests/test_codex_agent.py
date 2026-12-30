"""Exercise the installed Harbor extension without Docker, user keys or inference."""

import importlib.util
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from experiments.codex import run
from experiments.codex.prepare import MODEL, VERSION


@unittest.skipUnless(importlib.util.find_spec("harbor"), "requires the optional Harbor installation")
class CheckedCodexTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "HARBOR_TELEMETRY": "0", "LITELLM_LOCAL_MODEL_COST_MAP": "True", "PYTHON_DOTENV_DISABLED": "1",
        }))
        from experiments.codex.agent import CheckedCodex, Codex, answer_policy

        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory)
        self.auth = self.path / "auth.json"
        self.auth.write_text("{}")
        self.auth.chmod(0o600)
        self.enterContext(patch.dict(os.environ, {
            "CODEX_AUTH_JSON_PATH": str(self.auth), "T03_LIVE": "1",
        }, clear=True))
        self.key = self.enterContext(patch.object(run, "local_key", return_value="test-only"))
        self.install = self.enterContext(patch.object(Codex, "setup", new_callable=AsyncMock))
        self.answer = self.enterContext(patch.object(Codex, "run", new_callable=AsyncMock))
        self.agent = CheckedCodex(logs_dir=self.path, model_name=f"openai/{MODEL}", version=VERSION)
        self.environment = SimpleNamespace(
            network_policy=answer_policy(), set_network_policy=AsyncMock(), session_id="trial__env",
            trial_paths=SimpleNamespace(trial_dir=self.path), exec=AsyncMock(side_effect=self.execute),
        )
        self.container = "mnt:[1]"
        self.version = f"codex-cli {VERSION}"
        self.probe = "PASS: offline Codex exec -> curl -> file -> Python -> tool output"
        self.steps = []

    def execute(self, *, command, user, timeout_sec):
        self.assertEqual(user, "agent")
        self.key.assert_not_called()
        self.assertEqual(self.auth.read_text(), "{}")
        if "readlink /proc/self/ns/mnt" in command:
            stage, output = "identity", self.container
        elif command.endswith("codex --version"):
            stage, output = "version", self.version
        else:
            self.assertIn("python3 -I -c", command)
            stage, output = "tool", self.probe
        self.steps.append(stage)
        return SimpleNamespace(stdout=output, stderr="", return_code=0)

    async def test_one_install_then_isolated_probe_then_one_fresh_answer(self):
        await self.agent.setup(self.environment)
        self.install.assert_awaited_once_with(self.environment)
        self.key.assert_not_called()
        await self.agent.run("task", self.environment, None)
        self.answer.assert_awaited_once_with(instruction="task", environment=self.environment, context=None)
        self.assertEqual(self.steps, ["identity", "version", "tool", "identity"])
        self.key.assert_called_once()
        self.assertEqual(json.loads(self.auth.read_bytes()), {"OPENAI_API_KEY": "test-only"})
        receipt = json.loads((self.path / "preflight.json").read_bytes())
        self.assertEqual(receipt["answer_container"], receipt["container"])
        with self.assertRaisesRegex(RuntimeError, "successful probe"):
            await self.agent.run("again", self.environment, None)
        self.answer.assert_awaited_once()

    async def test_failed_probe_blocks_auth_and_answer(self):
        self.probe = "no marker"
        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            await self.agent.setup(self.environment)
        with self.assertRaisesRegex(RuntimeError, "successful probe"):
            await self.agent.run("task", self.environment, None)
        self.key.assert_not_called()
        self.answer.assert_not_awaited()

    async def test_installed_version_must_match_before_probe(self):
        self.version = "codex-cli 0.0.1"
        with self.assertRaisesRegex(RuntimeError, "wrong installed"):
            await self.agent.setup(self.environment)
        self.assertEqual(self.steps, ["identity", "version"])
        self.key.assert_not_called()

    async def test_replaced_container_cannot_use_previous_probe(self):
        await self.agent.setup(self.environment)
        self.container = "mnt:[2]"
        with self.assertRaisesRegex(RuntimeError, "container changed"):
            await self.agent.run("task", self.environment, None)
        self.key.assert_not_called()
        self.answer.assert_not_awaited()

    async def test_network_change_blocks_auth_and_answer(self):
        await self.agent.setup(self.environment)
        self.environment.network_policy = None
        with self.assertRaisesRegex(RuntimeError, "network policy"):
            await self.agent.run("task", self.environment, None)
        self.key.assert_not_called()
        self.answer.assert_not_awaited()
