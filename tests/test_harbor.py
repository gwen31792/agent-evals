"""Exercise the T03 handoff locally. No Harbor installation or daemon required."""

import json
import os
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.check_t03_job import TASK, check_job
from analysis.run_t03 import FIXTURES

CONFIG = tomllib.loads((TASK / "task.toml").read_text())
COLLECT = CONFIG["verifier"]["collect"][0]["command"]
VERIFY = TASK / "tests/test.sh"


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def verify(app, output):
    return subprocess.run(
        [VERIFY, app, output],
        env={**os.environ, "T03_RECEIPT": str(app / "answer.sha256")},
        capture_output=True,
        text=True,
    )


class HarborTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="t03 job ")
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        self.app = self.job / "app"
        self.app.mkdir()
        self.answer = self.app / "answer.json"
        self.output = self.job / "verifier"

    def test_task_isolation_and_oracle_inputs(self):
        self.assertEqual(CONFIG["environment"]["network_mode"], "no-network")
        self.assertEqual(CONFIG["environment"]["workdir"], "/app")
        self.assertEqual(CONFIG["verifier"]["environment_mode"], "separate")
        self.assertEqual(CONFIG["verifier"]["env"]["T03_RECEIPT"], "/app/answer.sha256")
        self.assertEqual(CONFIG["artifacts"], ["/app/answer.json", "/app/answer.sha256"])
        self.assertEqual(CONFIG["solution"]["env"]["T03_SNAPSHOT"], "/solution/toplist.json")
        solution = shutil.copytree(TASK / "solution", self.job / "solution")
        snapshot = solution / "toplist.json"
        self.assertEqual(snapshot.read_bytes(), (FIXTURES / "toplist.json").read_bytes())
        subprocess.run(
            [solution / "solve.sh", self.app],
            env={**os.environ, "T03_SNAPSHOT": str(snapshot)},
            check=True,
        )
        expected = json.loads((TASK / "tests/expected.json").read_text())
        self.assertEqual(json.loads(self.answer.read_text()), expected)

    def test_lost_or_changed_submission_never_receives_a_grade(self):
        self.answer.write_text("[]")
        subprocess.run(["sh", "-c", COLLECT], cwd=self.app, check=True)
        for content in (None, "{"):
            with self.subTest(content=content):
                if content is None:
                    self.answer.unlink()
                else:
                    self.answer.write_text(content)
                result = verify(self.app, self.output)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("artifact transfer failed", result.stderr)
                self.assertFalse((self.output / "reward.json").exists())

    def test_absence_requires_matching_receipt(self):
        for data in (None, "", "missing"):
            with self.subTest(data=data):
                if data is not None:
                    (self.app / "answer.sha256").write_text(data)
                result = verify(self.app, self.output)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.output / "reward.json").exists())

    def test_intact_invalid_submission_is_an_answer_error(self):
        self.answer.write_text("{")
        subprocess.run(["sh", "-c", COLLECT], cwd=self.app, check=True)
        verify(self.app, self.output).check_returncode()
        self.assertEqual(json.loads((self.output / "reward.json").read_text()), {"correct": 0})
        diagnosis = json.loads((self.output / "diagnostics.json").read_text())
        self.assertEqual(diagnosis, {"reason": "invalid_json"})

    def make_job(self):
        # Synthetic Harbor 0.32 metadata, real collection hook and verifier.
        write_json(self.job / "result.json", {
            "id": "job", "finished_at": "2026-12-30T01:00:00Z", "n_total_trials": 2,
            "stats": {"n_completed_trials": 2, "n_errored_trials": 0},
        })
        for agent in ("oracle", "nop"):
            trial = self.job / f"{TASK.name}__{agent}"
            app = trial / "artifacts/app"
            app.mkdir(parents=True)
            if agent == "oracle":
                shutil.copyfile(FIXTURES / "answers/correct.json", app / "answer.json")
            subprocess.run(["sh", "-c", COLLECT], cwd=app, check=True)
            verify(app, trial / "verifier").check_returncode()
            write_json(app.parent / "manifest.json", [
                {
                    "source": source, "destination": f"artifacts{source}", "type": "file",
                    "status": "ok" if (app / Path(source).name).exists() else "failed",
                }
                for source in CONFIG["artifacts"]
            ])
            write_json(trial / "result.json", {
                "id": f"id-{agent}", "trial_name": trial.name, "task_name": TASK.name,
                "config": {"job_id": "job"}, "agent_info": {"name": agent},
                "verifier_environment_mode": "separate", "reward_valid": True,
                "exception_info": None,
                "verifier_result": {"rewards": {"correct": int(agent == "oracle")}},
            })

    def test_controls_match_by_id_and_artifacts(self):
        self.make_job()
        trials = check_job(self.job)
        for agent in ("oracle", "nop"):
            self.assertEqual(trials[agent], (f"id-{agent}", self.job / f"{TASK.name}__{agent}"))

    def test_failed_download_alone_does_not_establish_omission(self):
        self.make_job()
        receipt = self.job / f"{TASK.name}__nop/artifacts/app/answer.sha256"
        receipt.unlink()
        with self.assertRaisesRegex(ValueError, "id-nop.*artifact"):
            check_job(self.job)

    def test_bad_manifest_or_tampered_host_copy_fails_even_with_a_valid_reward(self):
        self.make_job()
        artifacts = self.job / f"{TASK.name}__oracle/artifacts"
        manifest = artifacts / "manifest.json"
        entries = json.loads(manifest.read_text())
        write_json(manifest, [entries[0] | {"status": "failed"}, entries[1]])
        with self.assertRaisesRegex(ValueError, "id-oracle.*artifact mismatch"):
            check_job(self.job)
        write_json(manifest, entries)
        with (artifacts / "app/answer.json").open("a") as answer:
            answer.write(" ")
        with self.assertRaisesRegex(ValueError, "id-oracle.*artifact transfer failed"):
            check_job(self.job)

    def test_transfer_and_grading_failures_are_distinguishable(self):
        self.make_job()
        trial = self.job / f"{TASK.name}__nop"
        path = trial / "result.json"
        result = json.loads(path.read_text())
        result["exception_info"] = {"exception_type": "RewardFileNotFoundError"}
        write_json(path, result)
        log = trial / "verifier/test-stdout.txt"
        log.write_text("artifact transfer failed: missing or inconsistent answer receipt")
        with self.assertRaisesRegex(ValueError, "id-nop.*artifact transfer failed"):
            check_job(self.job)
        log.write_text("grading failed: invalid_json")
        with self.assertRaisesRegex(ValueError, "id-nop.*: RewardFileNotFoundError"):
            check_job(self.job)

    def test_mixed_jobs_duplicate_ids_and_grading_errors_are_rejected(self):
        self.make_job()
        path = self.job / f"{TASK.name}__oracle/result.json"
        original = json.loads(path.read_text())
        for change in (
            {"config": {"job_id": "another-job"}},
            {"id": "id-nop"},
            {"exception_info": {"exception_type": "RewardFileNotFoundError"}},
            {"reward_valid": False},
            {"verifier_environment_mode": "shared"},
            {"verifier_result": {"rewards": {"correct": 0}}},
        ):
            with self.subTest(change=change):
                write_json(path, {**original, **change})
                with self.assertRaises(ValueError):
                    check_job(self.job)
