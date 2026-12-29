import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.run_t03 import FIXTURES, SCORER

SOLVE = SCORER.parents[1] / "solution" / "solve.sh"
VERIFY = SCORER.with_name("test.sh")


class ScriptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="t03 scripts ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.app = self.work / "app"
        self.app.mkdir()
        self.answer = self.app / "answer.json"
        self.logs = self.work / "logs" / "verifier"
        self.reward = self.logs / "reward.json"
        self.diagnostics = self.logs / "diagnostics.json"

    def assert_grade(self, correct, **details):
        subprocess.run([VERIFY, self.app, self.logs], cwd=self.work, check=True)
        reward = json.loads(self.reward.read_text(encoding="utf-8"))
        self.assertEqual(reward, {"correct": correct})
        self.assertIs(type(reward["correct"]), int)
        if details:
            self.assertEqual(json.loads(self.diagnostics.read_text(encoding="utf-8")), details)
        else:
            self.assertFalse(self.diagnostics.exists())

    def test_reference_solution_passes(self):
        subprocess.run([SOLVE, self.app], cwd=self.work, check=True)
        self.assert_grade(1)

    def test_gapped_snapshot_changes_answer_and_reports_first_mismatch(self):
        # Run a standalone copy without any adjacent reference or answer files.
        solve = shutil.copy(SOLVE, self.work)
        snapshot = FIXTURES / "toplist-gapped.json"
        subprocess.run([solve, self.app, snapshot], cwd=self.work, check=True)
        rows = json.loads(self.answer.read_text(encoding="utf-8"))
        self.assertEqual([r["rank"] for r in rows], [2, 4, 8, 10, 12, 14, 16, 18, 20, 22])
        self.assert_grade(0, reason="wrong_rank", index=2)

    def test_solution_reads_tags_and_ids_from_snapshot(self):
        snapshot = self.work / "toplist.json"
        data = json.loads((FIXTURES / "toplist.json").read_text(encoding="utf-8"))
        data["items"] = [
            {"rank": 2, "gallery_id": 1002, "tags": ["l:japanese"]},
            {"rank": 3, "gallery_id": 9876, "tags": ["other", "l:chinese"]},
        ]
        snapshot.write_text(json.dumps(data), encoding="utf-8")
        subprocess.run([SOLVE, self.app, snapshot], cwd=self.work, check=True)
        rows = json.loads(self.answer.read_text(encoding="utf-8"))
        self.assertEqual(rows, [{"rank": 3, "gallery_id": 9876}])

    def test_solution_rejects_another_period(self):
        snapshot = self.work / "toplist.json"
        data = {"list_date": "2026-12-01", "period_type": "month", "items": []}
        snapshot.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run([SOLVE, self.app, snapshot], cwd=self.work, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"daily toplist", result.stderr)
        self.assertFalse(self.answer.exists())

    def test_wrong_count_scores_zero(self):
        shutil.copyfile(FIXTURES / "answers" / "rank-limit.json", self.answer)
        self.assert_grade(0, reason="wrong_count")

    def test_missing_submission_scores_zero(self):
        self.assert_grade(0, reason="missing_file")

    def test_broken_submission_scores_zero(self):
        self.answer.write_text("{", encoding="utf-8")
        self.assert_grade(0, reason="invalid_json")

    def test_broken_reference_leaves_no_reward_even_if_logs_exist(self):
        verify = shutil.copy(VERIFY, self.work)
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
