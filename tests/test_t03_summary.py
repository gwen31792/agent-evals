"""T03 process and outcome counts must stay independent."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from analysis import summarize_t03
from analysis.classify_path import path_counts
from analysis.run_t03 import FIXTURES, replay, replay_paths

TRACES = FIXTURES / "trajectories.jsonl"


class PathCountTests(unittest.TestCase):
    def test_no_answer_or_scorer_needed_for_paths(self):
        with patch("analysis.run_t03.subprocess.check_output", side_effect=AssertionError):
            paths = list(replay_paths(TRACES))
        self.assertTrue(all("correct" not in row and "ideal_path_success" not in row for row in paths))
        counts = path_counts(row["ideal_path"] for row in paths)
        self.assertEqual(counts, {"total": 14, "known": 12, "ideal": 3, "non_ideal": 9,
                                  "unknown": 2, "ideal_path_rate": 3 / 12, "path_coverage": 12 / 14})
        for answer in ("correct.json", "rank-limit.json"):
            rows = replay(FIXTURES / "answers" / answer, TRACES)
            self.assertEqual(path_counts(row["ideal_path"] for row in rows), counts)

    def test_all_combinations_and_infrastructure_exclusion(self):
        rows = [{"infrastructure_error": None, "correct": correct, "ideal_path": path}
                for correct in (1, 0) for path in (1, 0, None)]
        rows.append({"infrastructure_error": "code_mode_host", "correct": 0, "ideal_path": None})
        report = summarize_t03.summarize(rows)
        self.assertEqual((report["valid"], report["excluded"]), (6, 1))
        self.assertEqual(report["paths"]["ideal"], 2)
        self.assertEqual(report["paths"]["non_ideal"], 2)
        self.assertEqual(report["paths"]["unknown"], 2)
        self.assertEqual(report["paths"]["path_coverage"], 4 / 6)
        self.assertEqual(report["answers"], {"correct": 3, "incorrect": 3, "accuracy": 0.5})
        wrong = summarize_t03.summarize([row | {"correct": 0} for row in rows])
        self.assertEqual(wrong["paths"], report["paths"])
        self.assertEqual(wrong["answers"]["accuracy"], 0)
        unknown = summarize_t03.summarize([row | {"ideal_path": None} for row in rows])
        self.assertEqual(unknown["answers"], report["answers"])
        self.assertIsNone(unknown["paths"]["ideal_path_rate"])
        self.assertEqual(unknown["paths"]["path_coverage"], 0)

    def test_no_denominator_is_not_zero_percent(self):
        summary = summarize_t03.summarize([])
        self.assertIsNone(summary["paths"]["ideal_path_rate"])
        self.assertIsNone(summary["paths"]["path_coverage"])
        self.assertIsNone(summary["answers"]["accuracy"])
        for invalid in (True, 2, "1", 1.0):
            with self.assertRaises(ValueError):
                path_counts([invalid])


class JobSummaryTests(unittest.TestCase):
    def setUp(self):
        self.job = Path(self.enterContext(TemporaryDirectory()))
        self.review = self.job / "reviewed-events.jsonl"
        self.trace = json.loads(TRACES.read_text().splitlines()[0])
        info = {"name": "codex", "version": "test", "model_info": {"provider": "openai"}}
        self.enterContext(patch.object(summarize_t03, "single_trial", return_value=({}, None, {"agent_info": info})))
        self.enterContext(patch.object(summarize_t03, "check_codex", return_value={
            "job_id": "job", "trial_id": self.trace["trial_id"], "model": "test", "correct": 0,
        }))

    def test_wrong_answer_can_follow_ideal_path(self):
        self.review.write_text(json.dumps(self.trace | {"ideal_path_success": 0, "correct": 1}))
        report = summarize_t03.summarize_jobs([self.job])
        self.assertEqual(report["groups"][0]["paths"]["ideal"], 1)
        self.assertEqual(report["total"]["answers"]["incorrect"], 1)
        with self.assertRaisesRegex(ValueError, "duplicate trial"):
            summarize_t03.summarize_jobs([self.job, self.job])

    def test_pending_unresolved_or_invalid_review_cannot_change_answer(self):
        self.assertEqual(summarize_t03.read_trial(self.job)["path_status"], "pending")
        self.review.write_text(json.dumps(self.trace | {"complete": False}))
        self.assertEqual(summarize_t03.read_trial(self.job)["path_status"], "unknown")
        for change in ({"trial_id": "other"}, {"prompt": "P2"}):
            self.review.write_text(json.dumps(self.trace | change))
            with patch("sys.stderr"):
                report = summarize_t03.summarize_jobs([self.job])
            self.assertEqual(report["trials"][0]["path_status"], "invalid_review")
            self.assertEqual(report["total"]["paths"]["unknown"], 1)
            self.assertEqual(report["total"]["answers"]["incorrect"], 1)
