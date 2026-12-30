"""Shared T03 task isolation, credentials and standalone checks for native CLIs."""

import asyncio
import json
import os
import uuid
from pathlib import Path

from experiments.pilot import prepare as pilot

ROOT = Path(__file__).resolve().parents[1]


def stage(directory, *, host):
    snapshot = pilot.stage(directory)
    config = directory / "task.toml"
    # Harbor runs the health check and agent.setup() under the baseline.
    # agent.run() needs an explicit override: extra_allowed_hosts alone
    # cannot tighten a public baseline.
    text = pilot.replace_once(
        config.read_text(encoding="utf-8"), 'network_mode = "no-network"', 'network_mode = "public"',
    )
    text = pilot.replace_once(
        text, '[agent]\nuser = "agent"\ntimeout_sec = 60',
        '[agent]\nuser = "agent"\ntimeout_sec = 300\n'
        f'network_mode = "allowlist"\nallowed_hosts = ["{host}"]',
    )
    # A separate verifier otherwise inherits the public setup policy.
    text = pilot.replace_once(text, "[verifier]\n", '[verifier]\nnetwork_mode = "no-network"\n')
    config.write_text(text + """
[verifier.environment]
network_mode = "no-network"
workdir = "/app"
cpus = 1
memory_mb = 512
""", encoding="utf-8")
    return snapshot


def prepare_task(destination, host):
    return pilot.prepare(destination, build=lambda directory: stage(directory, host=host))


def harbor_env():
    # Neither the installer nor the offline fixture should inherit credentials
    # or endpoint overrides from the interactive shell.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "DOCKER_HOST",
                                      "DOCKER_CONTEXT", "DOCKER_CONFIG") if k in os.environ}
    return env | {"PYTHONPATH": str(ROOT), "HARBOR_TELEMETRY": "0", "LITELLM_LOCAL_MODEL_COST_MAP": "True",
                  "PYTHON_DOTENV_DISABLED": "1"}


def local_key(name):
    from dotenv import dotenv_values

    path = ROOT / ".env"
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("expected a private .env file (chmod 600)")
    key = dotenv_values(path, interpolate=False).get(name)
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise ValueError(f"missing or invalid {name} in .env")
    return key


def check_policies(plan, host):
    expected = {
        "agent_env_baseline": ("public", []),
        "agent_phase": ("allowlist", [host]),
        "verifier_env_baseline": ("no-network", []),
        "verifier_phase": ("no-network", []),
    }
    for phase, limits in expected.items():
        policy = getattr(plan, phase)
        if policy is None or (policy.network_mode, policy.allowed_hosts) != limits:
            raise ValueError(f"unexpected effective network policy: {phase}")


async def check_installation(config, destination, host, executable):
    from harbor.agents.factory import AgentFactory
    from harbor.environments.docker.docker import DockerEnvironment
    from harbor.models.job.config import JobConfig
    from harbor.models.task.task import Task
    from harbor.models.task.verifier_mode import resolve_task_verifier_mode
    from harbor.models.trial.paths import TrialPaths
    from harbor.trial.network_policy import resolve_trial_network_plan

    task = Task(destination)
    job = JobConfig.model_validate(config)
    plan = resolve_trial_network_plan(
        task.config, job.agents[0], job.environment, job.verifier, None,
        verifier_mode=resolve_task_verifier_mode(task.config),
    )
    check_policies(plan, host)
    session = "t03-setup-" + uuid.uuid4().hex[:12]
    paths = TrialPaths(destination.parent / "checks" / session)
    paths.mkdir()
    agent = AgentFactory.create_agent_from_config(job.agents[0], logs_dir=paths.agent_dir)
    env = DockerEnvironment(
        destination / "environment", task.name, session, paths, task.config.environment,
        network_policy=plan.agent_env_baseline, phase_network_policies=[plan.agent_phase],
        auto_mounts=[],
    )
    print(f"Harbor setup check: {paths.trial_dir}", flush=True)

    async def command(script, timeout=30):
        result = await env.exec(command=script, user=task.config.agent.user, timeout_sec=timeout)
        if result.return_code:
            raise RuntimeError(f"check failed ({result.return_code}): {result.stderr} {result.stdout}")
        return (result.stdout or "").strip()

    try:
        await env.start(force_build=False)
        await env.run_healthcheck()
        await command(f'! command -v {executable} && test ! -f ~/.nvm/nvm.sh && '
                      'test -z "$OPENAI_API_KEY$OPENROUTER_API_KEY$ANTHROPIC_AUTH_TOKEN$AGY_LLM_GATEWAY_API_KEY"')
        await command("python3 -I -c 'import socket; socket.getaddrinfo(\"registry.npmjs.org\", 443)'")
        print("Fresh container, running the same Harbor setup as a live trial", flush=True)
        with env.with_default_user(task.config.agent.user):
            timeout = job.agents[0].override_setup_timeout_sec or agent.DEFAULT_SETUP_TIMEOUT_SEC
            await asyncio.wait_for(agent.setup(environment=env), timeout=timeout)
        report = json.loads((paths.trial_dir / "preflight.json").read_bytes())
        print(report["cli"], report["tool"], sep="\n", flush=True)
    finally:
        await env.stop(delete=True)
    (paths.trial_dir / "check.json").write_text(json.dumps(report, indent=2) + "\n")
