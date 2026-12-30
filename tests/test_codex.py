"""Synthetic Codex events, real local regrading. No .env, Docker or API."""

import json
import os
import shutil
import socket
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from analysis.check_t03_codex import check_job
from analysis.check_t03_job import TASK, read_json
from analysis.run_t03 import FIXTURES
from experiments.codex import run, smoke
from experiments.codex.preflight import check_policies
from experiments.codex.prepare import ADAPTER, MODEL, VERSION, prepare
from experiments.pilot.archive import Archive, digest
from experiments.pilot.prepare import ORIGIN
from tests.test_harbor import COLLECT, verify, write_json


def lines(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def instant(second):
    return f"2026-01-01T00:00:{second:02d}Z"


class CodexTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "job"
        self.trial = self.job / "trial"
        self.agent = self.trial / "agent"
        self.archive = Archive((FIXTURES / "toplist.json").read_bytes())
        self.task = self.root / TASK.name
        prepare(self.task)

    def test_scope_and_isolation(self):
        config = tomllib.loads((self.task / "task.toml").read_text())
        self.assertEqual(config["environment"]["network_mode"], "public")
        self.assertNotIn("codex", config["environment"]["healthcheck"]["command"])
        self.assertEqual(config["agent"], {"timeout_sec": 300, "user": "agent",
                                          "network_mode": "allowlist", "allowed_hosts": ["api.openai.com"]})
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertEqual(config["verifier"]["network_mode"], "no-network")
        self.assertEqual(config["verifier"]["environment"]["network_mode"], "no-network")
        prompt = (TASK / "instruction.md").read_text().replace("ehentai-toplist-archive.com", ORIGIN)
        self.assertEqual((self.task / "instruction.md").read_text(), prompt)
        image = self.task / "environment"
        self.assertEqual((image / ".dockerignore").read_text().strip(), "*")
        self.assertEqual((image / "Dockerfile").read_bytes(), (TASK / "environment/Dockerfile").read_bytes())
        self.assertFalse(any(p.name in (".env", "expected.json", "solve.sh") for p in image.rglob("*")))
        (image / "old").touch()
        with self.assertRaisesRegex(ValueError, "previous task"):
            prepare(self.task)

    def test_scope_rejects_preinstallation_version_drift_multiple_trials_and_fallback(self):
        agent = {"import_path": ADAPTER, "model_name": f"openai/{MODEL}", "extra_allowed_hosts": ["api.openai.com"],
                 "kwargs": {"version": VERSION, "disable_web_search": True}}
        config = {"tasks": [{"path": f"private/codex-auto/{TASK.name}"}], "agents": [agent], "n_samples": 1,
                  "n_concurrent_trials": 1, "retry": {"max_retries": 0},
                  "environment": {"type": "docker", "delete": True}}
        run.check_scope(config)
        for change in ({"n_samples": 2}, {"retry": {"max_retries": 1}}, {"agents": [agent, agent]},
                       {"agents": [agent | {"name": "codex"}]}, {"agents": [agent | {"import_path": "other"}]},
                       {"agents": [agent | {"kwargs": agent["kwargs"] | {"skip_install": True}}]},
                       {"agents": [agent | {"kwargs": agent["kwargs"] | {"version": "latest"}}]},
                       {"agents": [agent | {"model_name": "other"}]}, {"agents": [agent | {"extra_allowed_hosts": []}]}):
            with self.assertRaises(ValueError):
                run.check_scope(config | change)

    def test_resolved_policy_rejects_inherited_public_or_extra_egress(self):
        public = SimpleNamespace(network_mode="public", allowed_hosts=[])
        restricted = SimpleNamespace(network_mode="allowlist", allowed_hosts=["api.openai.com"])
        offline = SimpleNamespace(network_mode="no-network", allowed_hosts=[])
        plan = dict(agent_env_baseline=public, agent_phase=restricted,
                    verifier_env_baseline=offline, verifier_phase=offline)
        check_policies(SimpleNamespace(**plan))
        for phase in ("agent_phase", "verifier_env_baseline", "verifier_phase"):
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                check_policies(SimpleNamespace(**(plan | {phase: public})))
        restricted.allowed_hosts.append("registry.npmjs.org")
        with self.assertRaises(ValueError):
            check_policies(SimpleNamespace(**plan))

    def test_no_model_probe_does_not_inherit_login_or_load_key(self):
        with (patch.dict(os.environ, {"OPENAI_API_KEY": "ignored", "CODEX_AUTH_JSON_PATH": "ignored"}),
              patch.dict("sys.modules", {"yaml": unittest.mock.Mock()}),
              patch.object(run, "check_scope"), patch.object(run, "local_key") as key,
              patch.object(run.subprocess, "run") as launch):
            self.assertEqual(run.run(smoke_only=True), 0)
            key.assert_not_called()
            launch.assert_called_once()
            self.assertIn("experiments.codex.preflight", launch.call_args.args[0])
            env = launch.call_args.kwargs["env"]
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("CODEX_AUTH_JSON_PATH", env)
            self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")

    def test_probe_rejects_public_access_and_never_adds_a_site_request(self):
        with (patch.object(smoke.socket, "getaddrinfo") as resolve,
              patch.object(smoke.socket, "create_connection") as connect):
            with self.assertRaisesRegex(SystemExit, "registry still resolves"):
                smoke.check_network()
            connect.assert_not_called()
            resolve.side_effect = [[], socket.gaierror()]
            smoke.check_network()
            connect.assert_called_once_with(("127.0.0.1", 8080), timeout=5)
            connect.return_value.__enter__.return_value.sendall.assert_not_called()

    def test_live_launch_only_starts_one_harbor_process_with_empty_auth(self):
        def stopped_before_auth(command, *, env, **kwargs):
            self.assertEqual(Path(command[0]).name, "harbor")
            self.assertEqual(command[1], "run")
            self.assertEqual(env["T03_LIVE"], "1")
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertEqual(read_json(Path(env["CODEX_AUTH_JSON_PATH"])), {})
            return SimpleNamespace(returncode=1)

        with (patch.dict("sys.modules", {"yaml": unittest.mock.Mock()}),
              patch.object(run, "check_scope"), patch.object(run, "prepare"),
              patch.object(run, "smoke") as standalone, patch("builtins.print"),
              patch.object(run, "local_key") as key,
              patch.object(run.subprocess, "run", side_effect=stopped_before_auth) as launch):
            with self.assertRaisesRegex(RuntimeError, "before API key injection"):
                run.run(live=True)
            key.assert_not_called()
            standalone.assert_not_called()
            launch.assert_called_once()
            self.assertFalse(Path(launch.call_args.kwargs["env"]["CODEX_AUTH_JSON_PATH"]).exists())

    def request(self, path, index):
        status, media, body, _ = self.archive.render(path, {})
        return {"request_id": f"{index:032x}", "instance": "e" * 32, "snapshot_sha256": self.archive.sha256,
                "started_at": instant(index), "status": status, "path": path, "params": {}, "media_type": media,
                "method": "GET", "bytes": len(body), "response_sha256": digest(body)}

    def fixture(self, *, failed=True):
        app = self.trial / "artifacts/app"
        app.mkdir(parents=True)
        site = app.parent / "archive"
        site.mkdir()
        requests = [self.request("/healthz", 1)]
        if not failed:
            shutil.copy(FIXTURES / "answers/correct.json", app / "answer.json")
            requests.append(self.request("/", 4))
        lines(site / "requests.jsonl", requests)
        subprocess.run(["sh", "-c", COLLECT], cwd=app, check=True)
        verify(app, self.trial / "verifier").check_returncode()
        manifest = [{"source": f"/app/{name}", "destination": f"artifacts/app/{name}", "type": "file",
                     "status": "ok" if (app / name).exists() else "failed"} for name in ("answer.json", "answer.sha256")]
        write_json(app.parent / "manifest.json", manifest + [{"service": "archive", "source": "/tmp/requests.jsonl",
                   "destination": "artifacts/archive/requests.jsonl", "type": "file", "status": "ok"}])
        (self.trial / "trial.log").write_text(
            "Healthcheck passed\nCollect hook in service 'main' completed\nMain service stopped\n"
            "Collecting sidecar artifacts from services: ['archive']\n"
        )
        task = {"name": TASK.name, "path": f"private/codex/{TASK.name}", "digest": "sha256:" + "a" * 64}
        agent = {"name": "codex", "model_name": f"openai/{MODEL}", "extra_allowed_hosts": ["api.openai.com"],
                 "kwargs": {"disable_web_search": True, "skip_install": True, "version": VERSION}}
        locked = {"task": task, "agent": agent}
        write_json(self.trial / "lock.json", locked)
        write_json(self.job / "lock.json", {"trials": [locked], "n_concurrent_trials": 1, "retry": {"max_retries": 0}})
        counts = {"n_input_tokens": 30, "n_cache_tokens": 5, "n_output_tokens": 12, "cost_usd": None}
        score = int(not failed)
        group = {"reward_stats": {"correct": {str(score): ["trial"]}}}
        write_json(self.job / "result.json", {
            "id": "job", "finished_at": instant(8), "n_total_trials": 1, "stats": counts | {
                "n_completed_trials": 1, "n_errored_trials": 0, "n_retries": 0,
                "evals": {f"codex__{MODEL}__adhoc": group}},
        })
        write_json(self.trial / "result.json", {
            "id": "trial-id", "trial_name": "trial", "task_name": TASK.name,
            "config": locked | {"job_id": "job", "trial_name": "trial", "environment": {"type": "docker"}},
            "started_at": instant(0), "finished_at": instant(7), "agent_result": counts,
            "agent_execution": {"started_at": instant(2), "finished_at": instant(6)},
            "agent_info": {"name": "codex", "version": VERSION, "model_info": {"name": MODEL, "provider": "openai"}},
            "exception_info": None, "verifier_environment_mode": "separate", "reward_valid": True,
            "verifier_result": {"rewards": {"correct": score}},
        })
        usage = {"input_tokens": 30, "cached_input_tokens": 5, "output_tokens": 12}
        output = "failed to spawn code-mode host /test" if failed else "done"
        (self.agent / "sessions").mkdir(parents=True)
        lines(self.agent / "codex.txt", [{"type": "thread.started", "thread_id": "session"},
                                         {"type": "turn.completed", "usage": usage}])
        self.native = self.agent / "sessions/rollout-test.jsonl"
        lines(self.native, [
            {"timestamp": instant(t), "type": kind, "payload": payload} for t, kind, payload in (
                (2, "session_meta", {"id": "session", "cli_version": VERSION, "model_provider": "openai", "cwd": "/app"}),
                (2, "turn_context", {"model": MODEL}),
                (3, "response_item", {"type": "custom_tool_call", "call_id": "a", "name": "exec", "input": "command"}),
                (5, "response_item", {"type": "custom_tool_call_output", "call_id": "a", "output": output}),
                (5, "event_msg", {"type": "token_count", "info": {"total_token_usage": usage}}),
            )
        ])
        self.atif = self.agent / "trajectory.json"
        write_json(self.atif, {
            "schema_version": "ATIF-v1.7", "session_id": "session",
            "agent": {"name": "codex", "version": VERSION, "model_name": MODEL},
            "steps": [{"source": "user", "message": (self.task / "instruction.md").read_text()},
                      {"source": "agent", "model_name": MODEL, "tool_calls": [
                          {"tool_call_id": "a", "function_name": "exec", "arguments": {"input": "command"}}],
                       "observation": {"results": [{"source_call_id": "a", "content": output}]}}],
            "final_metrics": {"total_prompt_tokens": 30, "total_cached_tokens": 5, "total_completion_tokens": 12},
        })

    def test_missing_host_is_an_infrastructure_failure_even_when_harbor_completed(self):
        self.fixture()
        report = check_job(self.job)
        self.assertEqual(report["infrastructure_error"], "code_mode_host")
        self.assertEqual((report["correct"], report["diagnosis"]), (0, "missing_file"))
        self.assertEqual((report["tool_host_failures"], report["client_requests"], report["path"]), (1, 0, "unknown"))
        self.assertIsNone(report["estimated_usd"])

    def test_success_does_not_imply_discovery(self):
        self.fixture(failed=False)
        report = check_job(self.job)
        self.assertEqual((report["correct"], report["client_requests"], report["path"]), (1, 1, "needs_review"))
        self.assertIsNone(report["infrastructure_error"])
        (self.trial / "artifacts/app/answer.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "transfer failed"):
            check_job(self.job)

    def test_new_job_accepts_harbor_install_but_not_preinstalled_cli(self):
        self.fixture(failed=False)
        result = self.trial / "result.json"
        trial = read_json(result)
        config = trial["config"]
        config["task"]["path"] = f"private/codex-auto/{TASK.name}"
        config["agent"].pop("name")
        config["agent"]["import_path"] = ADAPTER
        receipt = {"name": "trial__env", "container": "mnt:[1]", "answer_container": "mnt:[1]",
                   "cli": f"codex-cli {VERSION}", "inference": "loopback fixture", "tool": "PASS: local tool"}
        write_json(self.trial / "preflight.json", receipt)
        for preinstalled in (True, False):
            if not preinstalled:
                del config["agent"]["kwargs"]["skip_install"]
            write_json(result, trial)
            locked = {k: config[k] for k in ("task", "agent")}
            write_json(self.trial / "lock.json", locked)
            write_json(self.job / "lock.json", {"trials": [locked], "n_concurrent_trials": 1,
                                               "retry": {"max_retries": 0}})
            if preinstalled:
                with self.assertRaisesRegex(ValueError, "unexpected Codex"):
                    check_job(self.job)
            else:
                self.assertEqual(check_job(self.job)["correct"], 1)
        write_json(self.trial / "preflight.json", receipt | {"answer_container": "mnt:[2]"})
        with self.assertRaisesRegex(ValueError, "same-container"):
            check_job(self.job)

    def test_reject_changed_session_outputs_usage_and_model(self):
        self.fixture()
        original = self.atif.read_text()
        for change in (lambda d: d.update(session_id="old"),
                       lambda d: d["steps"][-1].update(model_name="fallback"),
                       lambda d: d["steps"][-1]["observation"]["results"][0].update(content="other"),
                       lambda d: d["final_metrics"].update(total_prompt_tokens=15)):
            data = json.loads(original)
            change(data)
            write_json(self.atif, data)
            with self.assertRaises(ValueError):
                check_job(self.job)
        self.atif.write_text(original)
        self.native.write_text(self.native.read_text().replace(instant(5), instant(9)))
        with self.assertRaisesRegex(ValueError, "outside"):
            check_job(self.job)

    def test_native_text_blocks_match_atif_only_with_exact_content_and_order(self):
        self.fixture(failed=False)
        events = [json.loads(line) for line in self.native.read_text().splitlines()]
        blocks = [{"type": "input_text", "text": "Output:\n"}, {"type": "input_text", "text": "10\n"}]
        output = next(e["payload"] for e in events if e["payload"].get("type") == "custom_tool_call_output")
        output["output"] = blocks
        lines(self.native, events)
        atif = read_json(self.atif)
        atif["steps"][-1]["observation"]["results"][0]["content"] = "Output:\n\n10\n"
        write_json(self.atif, atif)
        self.assertEqual(check_job(self.job)["tool_host_failures"], 0)
        for bad in (blocks[::-1], blocks[:1], [*blocks, {"type": "input_image"}], []):
            output["output"] = bad
            lines(self.native, events)
            with self.subTest(output=bad), self.assertRaises(ValueError):
                check_job(self.job)

    def test_invalidated_http_and_locks(self):
        self.fixture()
        path = self.trial / "artifacts/archive/requests.jsonl"
        probe = self.request("/healthz", 1)
        for events in ([probe, probe], [probe, self.request("/", 9)], [probe | {"bytes": 0}]):
            lines(path, events)
            with self.assertRaises(ValueError):
                check_job(self.job)
        lines(path, [probe])
        lock = self.trial / "lock.json"
        write_json(lock, read_json(lock) | {"unexpected": True})
        with self.assertRaisesRegex(ValueError, "unexpected Codex"):
            check_job(self.job)
