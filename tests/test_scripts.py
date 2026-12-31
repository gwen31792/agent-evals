import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.check_t03_job import SCORER
from tests.test_harbor import grading


class ScriptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="t03 scripts ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.app = self.work / "app"
        self.app.mkdir()
        self.answer = self.app / "answer.json"
        self.logs = self.work / "logs" / "verifier"
        self.tests = self.work / "tests"
        shutil.copytree(SCORER.parent, self.tests)
        self.verify = self.tests / "test.sh"
        (self.tests / "expected.json").write_bytes(grading().truth)
        self.reward = self.logs / "reward.json"
        self.diagnostics = self.logs / "diagnostics.json"

    def assert_grade(self, correct, **details):
        subprocess.run([self.verify, self.app, self.logs], cwd=self.work, check=True)
        reward = json.loads(self.reward.read_text(encoding="utf-8"))
        self.assertEqual(reward, {"correct": correct})
        self.assertIs(type(reward["correct"]), int)
        if details:
            self.assertEqual(json.loads(self.diagnostics.read_text(encoding="utf-8")), details)
        else:
            self.assertFalse(self.diagnostics.exists())

    def test_valid_submission(self):
        self.answer.write_bytes(grading().truth)
        self.assert_grade(1)

    def test_wrong_count_scores_zero(self):
        self.answer.write_text("[]")
        self.assert_grade(0, reason="wrong_count")

    def test_missing_submission_scores_zero(self):
        self.assert_grade(0, reason="missing_file")

    def test_broken_submission_scores_zero(self):
        self.answer.write_text("{", encoding="utf-8")
        self.assert_grade(0, reason="invalid_json")

    def test_broken_reference_leaves_no_reward_even_if_logs_exist(self):
        verify = shutil.copy(self.verify, self.work)
        shutil.copy(SCORER, self.work)
        (self.work / "expected.json").write_text("{", encoding="utf-8")
        self.logs.mkdir(parents=True)
        self.reward.write_text('{"correct": 0}', encoding="utf-8")
        self.diagnostics.write_text('{"reason": "missing_file"}', encoding="utf-8")

        result = subprocess.run([verify, self.app, self.logs], cwd=self.work, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"grading failed: invalid_json", result.stderr)
        self.assertFalse(self.reward.exists())
        self.assertFalse(self.diagnostics.exists())
