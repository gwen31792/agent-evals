"""Exercise the pinned Harbor installer in a fresh sandbox. No user credentials."""

import asyncio
import json
import uuid

from .prepare import DESTINATION, HERE, prepare


def check_policies(plan):
    expected = {
        "agent_env_baseline": ("public", []),
        "agent_phase": ("allowlist", ["api.openai.com"]),
        "verifier_env_baseline": ("no-network", []),
        "verifier_phase": ("no-network", []),
    }
    for phase, limits in expected.items():
        policy = getattr(plan, phase)
        if policy is None or (policy.network_mode, policy.allowed_hosts) != limits:
            raise ValueError(f"unexpected effective network policy: {phase}")


async def check():
    import yaml
    from harbor.agents.factory import AgentFactory
    from harbor.environments.docker.docker import DockerEnvironment
    from harbor.models.job.config import JobConfig
    from harbor.models.task.task import Task
    from harbor.models.task.verifier_mode import resolve_task_verifier_mode
    from harbor.models.trial.paths import TrialPaths
    from harbor.trial.network_policy import resolve_trial_network_plan
    from .run import check_scope

    config = yaml.safe_load((HERE / "job.yaml").read_text(encoding="utf-8"))
    check_scope(config)
    prepare()
    task = Task(DESTINATION)
    job = JobConfig.model_validate(config)
    plan = resolve_trial_network_plan(
        task.config, job.agents[0], job.environment, job.verifier, None,
        verifier_mode=resolve_task_verifier_mode(task.config),
    )
    check_policies(plan)
    session = "t03-setup-" + uuid.uuid4().hex[:12]
    paths = TrialPaths(DESTINATION.parent / "checks" / session)
    paths.mkdir()
    agent = AgentFactory.create_agent_from_config(job.agents[0], logs_dir=paths.agent_dir)
    env = DockerEnvironment(
        DESTINATION / "environment", task.name, session, paths, task.config.environment,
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
        await command("! command -v codex && test ! -f ~/.nvm/nvm.sh && test -z \"$OPENAI_API_KEY\"")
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


if __name__ == "__main__":
    asyncio.run(check())
