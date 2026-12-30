"""Harbor's Codex installer and runner, with one check between them."""

import json
import os
import shlex
import time
from urllib.parse import urlsplit

from harbor.agents.installed.codex import Codex
from harbor.models.task.config import NetworkPolicy

from .prepare import HERE, VERSION


def answer_policy():
    return NetworkPolicy(network_mode="allowlist", allowed_hosts=["api.openai.com"])


async def execute(environment, command, timeout=20):
    result = await environment.exec(command=command, user="agent", timeout_sec=timeout)
    if result.return_code != 0:
        raise RuntimeError(f"Codex preflight failed (exit {result.return_code}): {result.stderr}")
    return (result.stdout or "").strip()


async def clean_container(environment):
    if environment.network_policy != answer_policy():
        raise RuntimeError("unexpected network policy before Codex execution")
    # The archive shares the network namespace (and hostname) with main.
    # The mount namespace distinguishes their filesystems.
    return await execute(environment, """
        test "$PWD" = /app && test -z "$(ls -A /app)" &&
        test ! -e /installed-agent/codex-home && test ! -e /tmp/codex-secrets &&
        test -z "$OPENAI_API_KEY$CODEX_API_KEY" && readlink /proc/self/ns/mnt
    """)


class CheckedCodex(Codex):
    """Complete the probe during setup, outside the timed answer and its traces."""

    _checked = None

    async def setup(self, environment):
        self._checked = None
        if self.options.version != VERSION or self.options.skip_install:
            raise RuntimeError("expected a pinned Harbor install")
        started = time.monotonic()
        await super().setup(environment)
        installed = time.monotonic()
        # Harbor normally tightens the network just before run(). Tighten it
        # early for the probe and leave it restricted for the same container.
        await environment.set_network_policy(answer_policy())
        container = await clean_container(environment)
        activate = 'if [ -s "$HOME/.nvm/nvm.sh" ]; then . "$HOME/.nvm/nvm.sh"; fi; '
        version = await execute(environment, activate + "codex --version")
        if not container or version != f"codex-cli {VERSION}":
            raise RuntimeError("missing container identity or wrong installed Codex version")
        script = (HERE / "smoke.py").read_text(encoding="utf-8")
        output = await execute(environment, activate + "python3 -I -c " + shlex.quote(script), 70)
        if output != "PASS: offline Codex exec -> curl -> file -> Python -> tool output":
            raise RuntimeError("Codex tool probe did not confirm delivery")
        report = {
            "name": environment.session_id, "container": container, "cli": version,
            "setup_seconds": round(installed - started, 3),
            "probe_seconds": round(time.monotonic() - installed, 3),
            "inference": "loopback fixture", "tool": output,
        }
        # Host-side evidence only. Keep the probe out of agent logs and ATIF.
        self._report = environment.trial_paths.trial_dir / "preflight.json"
        self._report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        self._checked = (environment, container)

    async def run(self, instruction, environment, context):
        if not self._checked or self._checked[0] is not environment:
            raise RuntimeError("Codex execution requires a successful probe in this environment")
        _, container = self._checked
        self._checked = None
        if await clean_container(environment) != container:
            raise RuntimeError("the checked container changed before execution")
        report = json.loads(self._report.read_bytes())
        report["answer_container"] = container
        self._report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if os.environ.get("T03_LIVE") == "1":
            from .run import fill_auth

            if self._base_url or self._extra_env:
                raise RuntimeError("unexpected live endpoint or credential overrides")
            fill_auth()
        elif urlsplit(self._base_url or "").hostname != "127.0.0.1":
            raise RuntimeError("use experiments.codex.run --run for a live trial")
        await super().run(instruction=instruction, environment=environment, context=context)
