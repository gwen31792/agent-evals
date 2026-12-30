"""Synthetic native logs through Harbor's actual ATIF converters, with local regrading."""

import importlib.util
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from analysis.check_t03_job import TASK, read_json
from analysis.check_t03_openrouter import check_job, check_kimi_models, matches_prompt
from analysis.run_t03 import FIXTURES
from experiments.native import harbor_env
from experiments.openrouter.profiles import CLAUDE, DEEPSEEK, GEMINI, GLM, KIMI, QWEN
from experiments.openrouter.config import PLACEHOLDER
from experiments.pilot.archive import Archive, digest
from experiments.pilot.prepare import ORIGIN
from tests.test_codex import instant, lines
from tests.test_harbor import COLLECT, verify, write_json


def agy_message(prompt, model):
    # Antigravity CLI 1.6.4 records its metadata in the same USER_INPUT as T03.
    return (
        f"<USER_REQUEST>\n{prompt}\n</USER_REQUEST>\n"
        f"<ADDITIONAL_METADATA>\nThe current local time is: {instant(2)}.\n</ADDITIONAL_METADATA>\n"
        f"<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection` from None to {model}. "
        "No need to comment on this change if the user doesn't ask about it. "
        "If reporting what model you are, please use a human readable name instead of the exact string.\n"
        "</USER_SETTINGS_CHANGE>"
    )


class PromptTests(unittest.TestCase):
    def test_kimi_environment_alias_needs_bound_step_and_reply_models(self):
        alias = "__kimi_env_model__"
        model = "moonshotai/kimi-k3.1-pro"
        selected = {"provider": "openai", "model": model}
        other = selected | {"model": "moonshotai/other"}
        bound = {"type": "profile.bind", "agentId": "main", "modelAlias": alias}
        usage = {"type": "usage.record", "agentId": "main", "model": alias}
        end = {"type": "turn.ended", "agentId": "main", "reason": "completed",
               "modelSteps": [selected], "replyModel": selected}
        check_kimi_models([bound, usage, end], {model})
        for invalid in (
            [usage, end], [bound, usage, usage, end], [bound, usage, end | {"modelSteps": []}],
            [bound, usage, end | {"replyModel": other}], [bound, usage, end | {"modelSteps": [other]}],
            [bound, usage, end | {"replyModel": None}], [bound, usage, end | {"reason": "cancelled"}],
            [bound, usage, {"type": "llm.request", "model": alias}, end],
        ):
            with self.subTest(rows=invalid), self.assertRaises(ValueError):
                check_kimi_models(invalid, {model})

    def test_only_the_known_gemini_envelope_may_wrap_the_exact_task(self):
        model, prompt = "google/gemini-4-neon", "T03\n"
        message = agy_message(prompt, model)
        self.assertTrue(matches_prompt(message, prompt, GEMINI, model))
        self.assertTrue(matches_prompt(prompt, prompt, GEMINI, model))
        self.assertFalse(matches_prompt(message, prompt, CLAUDE, model))
        for altered in (message.replace(prompt, "T03 changed\n"), message.replace(model, "google/other"),
                        message + "\nother instructions", message.replace(instant(2), "other instructions"),
                        message + message):
            self.assertFalse(matches_prompt(altered, prompt, GEMINI, model))


@unittest.skipUnless(importlib.util.find_spec("harbor"), "requires the optional Harbor installation")
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, harbor_env() | {"OPENROUTER_API_KEY": PLACEHOLDER}, clear=True))
        self.job = Path(self.enterContext(TemporaryDirectory()))
        self.trial = self.job / "trial"
        self.logs = self.trial / "agent"
        self.logs.mkdir(parents=True)
        self.prompt = (TASK / "instruction.md").read_text().replace("ehentai-toplist-archive.com", ORIGIN)

    def native(self, profile, model, version):
        if profile == CLAUDE:
            native = self.logs / "sessions/projects/-app/session.jsonl"
            native.parent.mkdir(parents=True)
            common = {"sessionId": "session", "cwd": "/app", "version": version}
            tool = {"type": "tool_use", "id": "tool-1", "name": "Bash", "input": {"command": "echo ok"}}
            output = {"type": "tool_result", "tool_use_id": "tool-1", "content": "ok"}
            lines(native, [
                common | {"type": "user", "timestamp": instant(2), "message": {"content": self.prompt}},
                common | {"type": "assistant", "timestamp": instant(3), "message": {
                    "model": model, "id": "m", "content": [tool], "usage": {"input_tokens": 8, "output_tokens": 4}}},
                common | {"type": "user", "timestamp": instant(4), "message": {"content": [output]}},
            ])
            lines(self.logs / "claude-code.txt", [{"type": "result", "subtype": "success", "is_error": False,
                                                   "session_id": "session"}])
        elif profile == DEEPSEEK:
            native = self.logs / "dsh-events.jsonl"
            lines(native, [
                {"type": "session", "sessionId": "test", "model": model},
                {"type": "status", "phase": "step_start"},
                {"type": "tool_call", "callId": "tool-1", "tool": "bash", "input": {"command": "echo ok"}},
                {"type": "tool_result", "callId": "tool-1", "result": "ok"},
                {"type": "status", "phase": "step_end"},
                {"type": "final", "sessionId": "test", "reason": {"kind": "completed"}},
            ])
        elif profile == KIMI:
            native = self.logs / ".kimi-code/sessions/work/session_test/agents/main/wire.jsonl"
            native.parent.mkdir(parents=True)
            lines(native, [
                {"type": "turn.prompt", "input": [{"text": self.prompt}]},
                {"type": "context.append_loop_event", "event": {"type": "step.begin"}},
                {"type": "llm.request", "model": model},
                {"type": "context.append_loop_event", "event": {"type": "tool.call", "toolCallId": "tool-1",
                                                                 "name": "Shell", "args": {"command": "echo ok"}}},
                {"type": "context.append_loop_event", "event": {"type": "tool.result", "toolCallId": "tool-1",
                                                                 "result": {"output": "ok"}}},
                {"type": "context.append_loop_event", "event": {"type": "step.end"}},
                {"type": "turn.ended"},
            ])
        elif profile == QWEN:
            native = self.logs / "qwen-sessions/work/chats/test.jsonl"
            native.parent.mkdir(parents=True)
            common = {"sessionId": "test", "version": version, "model": model}
            tool = {"id": "tool-1", "name": "run_shell_command", "args": {"command": "echo ok"}}
            output = {"id": "tool-1", "response": {"output": "ok"}}
            lines(native, [
                common | {"type": "user", "message": {"parts": [{"text": self.prompt}]}},
                common | {"type": "assistant", "message": {"parts": [{"functionCall": tool}]}},
                common | {"type": "tool_result", "message": {"parts": [{"functionResponse": output}]}},
            ])
        elif profile == GLM:
            native = self.logs / "opencode-v2.txt"
            common = {"sessionID": "ses_test", "timestamp": 1700000000000}
            tool = {"type": "tool", "partID": "part-1", "sessionID": "ses_test", "id": "tool-1", "tool": "shell",
                    "state": {"status": "completed", "input": {"command": "echo ok"}, "output": "ok"}}
            lines(native, [
                common | {"type": "step_start", "part": {"type": "step-start"}},
                common | {"type": "tool_use", "part": tool},
                common | {"type": "step_finish", "part": {"tokens": {"input": 8, "output": 4}}},
                common | {"type": "text", "part": {"type": "text", "text": "done"}},
            ])
        else:
            native = self.logs / "sessions/brain/session/.system_generated/logs/transcript_full.jsonl"
            native.parent.mkdir(parents=True)
            lines(native, [
                {"type": "USER_INPUT", "step_index": 0, "content": agy_message(self.prompt, model), "created_at": instant(2)},
                {"type": "PLANNER_RESPONSE", "model": model, "step_index": 1, "created_at": instant(3), "tool_calls": [
                    {"name": "run_command", "args": {"CommandLine": "echo ok"}}]},
                {"type": "RUN_COMMAND", "step_index": 2, "content": "ok", "status": "DONE", "created_at": instant(4)},
            ])
            shutil.copy(native, self.logs / "antigravity-cli.trajectory.jsonl")
            lines(self.logs / "antigravity-stream.jsonl", [
                {"event": "init", "init": {"model": model}},
                {"event": "result", "result": {"status": "SUCCESS", "conversation_id": "session",
                                               "usage": {"input_tokens": 8, "output_tokens": 4}}},
            ])
        return native

    def fixture(self, profile, pin=None):
        from harbor.agents.factory import AgentFactory
        from harbor.models.agent.context import AgentContext
        from harbor.models.job.config import JobConfig

        config = profile.load_job()
        if pin is not None:
            import yaml
            from experiments.snapshots import prepare_config

            staging = Path(self.enterContext(TemporaryDirectory()))
            config = yaml.safe_load(prepare_config(config, pin, staging).read_bytes())
            task_dir = staging / config["tasks"][0]["path"]
        job = JobConfig.model_validate(config)
        version = job.agents[0].kwargs["version"]
        model = job.agents[0].model_name.removeprefix("openrouter/")
        native = self.native(profile, model, version)
        agent = AgentFactory.create_agent_from_config(job.agents[0], logs_dir=self.logs)
        agent.session_id = "trial__agent"
        if profile == DEEPSEEK:
            agent._last_instruction = self.prompt
        if profile == GLM:
            agent._instruction = self.prompt
        context = AgentContext()
        agent.populate_context_post_run(context)
        self.assertTrue((self.logs / "trajectory.json").is_file())
        task = {"path": config["tasks"][0]["path"], "name": TASK.name, "digest": "sha256:" + "a" * 64}
        locked = {"agent": job.agents[0].model_dump(mode="json", exclude_none=True), "task": task}
        write_json(self.trial / "lock.json", locked)
        write_json(self.job / "lock.json", {"trials": [locked], "retry": {"max_retries": 0}, "n_concurrent_trials": 1})
        write_json(self.trial / "preflight.json", {
            "name": "trial__env", "cli": f"{profile.executable} {version}", "container": "mnt:[42]",
            "answer_container": "mnt:[42]", "inference": "loopback fixture", "model": model,
            "protocol": profile.protocol, "base_url": profile.base_url,
            "tool": f"PASS: {model} -> curl -> file -> Python -> tool output",
        })
        group = {"reward_stats": {"correct": {"1": ["trial"]}}}
        write_json(self.job / "result.json", {
            "id": "job", "finished_at": instant(8), "n_total_trials": 1, "stats": {
                "n_completed_trials": 1, "n_errored_trials": 0, "n_retries": 0,
                "evals": {f"{profile.harness}__{model}__adhoc": group}},
        })
        write_json(self.trial / "result.json", {
            "id": "id", "task_name": TASK.name, "trial_name": "trial", "reward_valid": True, "exception_info": None,
            "verifier_environment_mode": "separate", "verifier_result": {"rewards": {"correct": 1}},
            "config": locked | {"job_id": "job", "trial_name": "trial", "environment": {"type": "docker"}},
            "agent_info": agent.to_agent_info().model_dump(), "agent_result": context.model_dump(),
            "started_at": instant(0), "finished_at": instant(7),
            "agent_execution": {"started_at": instant(2), "finished_at": instant(6)},
        })
        (self.trial / "trial.log").write_text("Healthcheck passed\nCollect hook in service 'main' completed\n"
                                              "Main service stopped\nCollecting sidecar artifacts from services: ['archive']\n")
        artifacts = self.trial / "artifacts"
        app = artifacts / "app"
        app.mkdir(parents=True)
        answer = task_dir / "tests/expected.json" if pin else FIXTURES / "answers/correct.json"
        shutil.copy(answer, app / "answer.json")
        subprocess.run(["sh", "-c", COLLECT], cwd=app, check=True)
        if pin:
            subprocess.run([task_dir / "tests/test.sh", app, self.trial / "verifier"], check=True,
                           env={**os.environ, "T03_RECEIPT": str(app / "answer.sha256")})
            site = Archive((task_dir / "environment/archive/toplist.json").read_bytes())
        else:
            verify(app, self.trial / "verifier").check_returncode()
            site = Archive((FIXTURES / "toplist.json").read_bytes())
        status, media, body, _ = site.render("/healthz", {})
        (artifacts / "archive").mkdir()
        lines(artifacts / "archive/requests.jsonl", [{
            "instance": "a" * 32, "request_id": "1" * 32, "snapshot_sha256": site.sha256, "started_at": instant(1),
            "path": "/healthz", "params": {}, "method": "GET", "status": status, "bytes": len(body),
            "media_type": media, "response_sha256": digest(body),
        }])
        write_json(artifacts / "manifest.json", [
            {"source": f"/app/{name}", "destination": f"artifacts/app/{name}", "type": "file", "status": "ok"}
            for name in ("answer.json", "answer.sha256")
        ] + [{"service": "archive", "source": "/tmp/requests.jsonl", "destination": "artifacts/archive/requests.jsonl",
              "type": "file", "status": "ok"}])
        return native

    def verify_routed_fixture(self, profile):
        from analysis.summarize_t03 import read_trial

        native = self.fixture(profile)
        report = check_job(self.job)
        self.assertEqual((report["correct"], report["tool_calls"], report["harness"]), (1, 1, profile.harness))
        self.assertEqual(read_trial(self.job)["model"], report["model"])
        original = native.read_text()
        native.write_text(original.replace("tool-1", "unrelated-call"))
        with self.assertRaisesRegex(ValueError, "native tool calls"):
            check_job(self.job)
        return native, original

    def test_batch_regrades_real_layout_without_live_calls(self):
        from analysis import batch_t03, report_t03
        from experiments import batch

        self.fixture(KIMI)
        root = Path(self.enterContext(TemporaryDirectory()))
        job = root / "t03-kimi-20260101T000000Z-12345678"
        self.enterContext(patch.object(batch_t03, "JOBS", root))
        self.enterContext(patch("builtins.print"))

        def synthetic_job(name, on_job, meter, snapshot):
            self.assertEqual(name, "kimi")
            self.assertIsNone(meter)
            on_job(job)
            shutil.copytree(self.job, job)
            return 0

        manifest = batch.plan(["kimi"], 1, 1, measure=False, fixed=True)
        directory = root / "report"
        self.assertEqual(batch.execute(manifest, directory, synthetic_job), 0)
        row, = batch_t03.replay(manifest)
        self.assertEqual((row["status"], row["correct"], row["path_match"]), ("valid", 1, None))
        self.assertEqual(row["agent_seconds"], 4)
        self.assertEqual(row["trial_seconds"], 7)
        original = {p.name: p.read_bytes() for p in directory.iterdir()}
        report_t03.write_report(directory, manifest, [row])
        self.assertEqual({p.name: p.read_bytes() for p in directory.iterdir()}, original)
        attempt, = manifest["attempts"]
        result_path = job / "trial/result.json"
        result = read_json(result_path)
        write_json(result_path, result | {"exception_info": {"exception_type": "VerifierTimeoutError"}})
        excluded = batch_t03.audit_attempt(attempt, manifest["agents"]["kimi"])
        self.assertEqual((excluded["status"], excluded["correct"]), ("excluded", 1))
        write_json(result_path, result | {"id": "wrong-id"})
        with self.assertRaisesRegex(ValueError, "trial_id"):
            batch_t03.replay(manifest)

    def test_deepseek_requires_completed_session(self):
        native, original = self.verify_routed_fixture(DEEPSEEK)
        native.write_text(original.replace("completed", "cancelled"))
        with self.assertRaisesRegex(ValueError, "DeepSeek session"):
            check_job(self.job)

    def test_round_specific_harbor_job_offline_without_staged_files(self):
        from analysis import batch_t03
        from experiments import batch

        manifest = batch.plan(["kimi"], 1, 10, measure=False)
        self.fixture(KIMI, manifest["snapshots"][0])
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(batch_t03, "JOBS", root))
        self.enterContext(patch("builtins.print"))

        def simulate(name, on_job, meter, snapshot):
            self.assertEqual(snapshot, manifest["snapshots"][0])
            dest = root / "t03-kimi-20260101T000000Z-abcdef12"
            on_job(dest)
            shutil.copytree(self.job, dest)
            return 0

        self.assertEqual(batch.execute(manifest, root / "report", simulate), 0)
        row, = batch_t03.replay(manifest)
        self.assertEqual((row["correct"], row["snapshot_sha256"]), (1, manifest["snapshots"][0]["sha256"]))

    def test_kimi_wire_request_must_match_model(self):
        native, original = self.verify_routed_fixture(KIMI)
        native.write_text(original.replace("moonshotai/kimi-k3.1-pro", "moonshotai/other"))
        with self.assertRaisesRegex(ValueError, "fallback"):
            check_job(self.job)

    def test_qwen_code_atif_name_and_session(self):
        native, original = self.verify_routed_fixture(QWEN)
        native.write_text(original.replace('"test"', '"other"'))
        with self.assertRaisesRegex(ValueError, "Qwen Code session"):
            check_job(self.job)

    def test_opencode_v2_rejects_mixed_sessions_missing_results_and_errors(self):
        native, original = self.verify_routed_fixture(GLM)
        native.write_text(original)
        self.assertEqual(check_job(self.job)["harness"], "opencode-v2")
        for changed, reason in (
            (original.replace("ses_test", "wrong", 1), "session"),
            (original.replace('"output": "ok"', '"output": null'), "incomplete native tool"),
            (original + '{"type":"error"}\n', "session"),
        ):
            self.assertNotEqual(original, changed)
            native.write_text(changed)
            with self.assertRaisesRegex(ValueError, reason):
                check_job(self.job)

    def test_claude_replay_and_hidden_fallback(self):
        native = self.fixture(CLAUDE)
        report = check_job(self.job)
        self.assertEqual((report["correct"], report["tool_calls"], report["path"]), (1, 1, "unknown"))
        native.write_text(native.read_text().replace("anthropic/claude-opus-5.6", "wrong-model"))
        with self.assertRaisesRegex(ValueError, "fallback"):
            check_job(self.job)

    def test_gemini_replay_and_wrong_conversation(self):
        native = self.fixture(GEMINI)
        report = check_job(self.job)
        self.assertEqual((report["input_tokens"], report["tool_calls"], report["session_id"]), (8, 1, "session"))
        native.write_text("{}\n")
        with self.assertRaisesRegex(ValueError, "conversation"):
            check_job(self.job)

    def test_gemini_native_prompt_and_planner_must_match_atif(self):
        native = self.fixture(GEMINI)
        original = native.read_text()
        model = GEMINI.load_job()["agents"][0]["model_name"].removeprefix("openrouter/")
        for changed, error in ((original.replace(instant(2), instant(1)), "prompts disagree"),
                               (original.replace(f'"model": "{model}"', '"model": "google/other"'), "fallback")):
            self.assertNotEqual(changed, original)
            native.write_text(changed)
            shutil.copy(native, self.logs / "antigravity-cli.trajectory.jsonl")
            with self.assertRaisesRegex(ValueError, error):
                check_job(self.job)

    def test_unexpected_model_in_usage_rejects_otherwise_valid_job(self):
        self.fixture(GEMINI)
        path = self.trial / "result.json"
        data = read_json(path)
        data["agent_result"]["model_usage"] = {"google/other": {"n_input_tokens": 1}}
        write_json(path, data)
        with self.assertRaisesRegex(ValueError, "unexpected model"):
            check_job(self.job)

    def test_wrong_gateway_preflight_or_tampered_submission_fails(self):
        self.fixture(GEMINI)
        receipt = self.trial / "preflight.json"
        original = read_json(receipt)
        for changes in ({"base_url": "https://wrong.invalid"}, {"answer_container": "mnt:[2]"}):
            write_json(receipt, original | changes)
            with self.assertRaisesRegex(ValueError, "preflight"):
                check_job(self.job)
        write_json(receipt, original)
        (self.trial / "artifacts/app/answer.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "transfer failed"):
            check_job(self.job)
