import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.run_t03 import FIXTURES, SCORER

EXPECTED = SCORER.with_name("expected.json")
ANSWERS = FIXTURES / "answers"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def from_snapshot(name):
    """Independently check frozen answers against the unsorted, unfiltered rows."""
    data = read_json(FIXTURES / name)
    matches = [row for row in data["items"] if "l:chinese" in row["tags"]]
    return [
        {"rank": row["rank"], "gallery_id": row["gallery_id"]}
        for row in sorted(matches, key=lambda row: row["rank"])[:10]
    ]


class AnswerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.answer = Path(temp.name) / "answer.json"
        self.reference = Path(temp.name) / "expected.json"
        self.valid = read_json(ANSWERS / "correct.json")

    def score(self, path=None, reference=None):
        command = [sys.executable, SCORER, path or self.answer]
        if reference is not None:
            command.extend(["--expected", reference])
        result = subprocess.run(command, capture_output=True, check=True)
        return json.loads(result.stdout)

    def submit(self, rows, reference=None):
        self.answer.write_text(json.dumps(rows), encoding="utf-8")
        return self.score(reference=reference)

    def test_frozen_reference_matches_raw_snapshot(self):
        data = read_json(FIXTURES / "toplist.json")
        self.assertEqual((data["list_date"], data["period_type"]), ("2026-12-01", "day"))
        self.assertEqual([r["rank"] for r in data["items"]], list(range(22, 0, -1)))
        self.assertEqual(from_snapshot("toplist.json"), read_json(EXPECTED))
        self.assertEqual(self.score(ANSWERS / "correct.json"), {"correct": 1})

    def test_rank_filter_is_not_result_limit(self):
        wrong = ANSWERS / "rank-limit.json"
        self.assertEqual(read_json(wrong), [r for r in self.valid if r["rank"] <= 10])
        self.assertEqual(self.score(wrong), {"correct": 0, "reason": "wrong_count"})
        self.assertEqual(self.submit([])["reason"], "wrong_count")

    def test_missing_rank_is_not_filled_or_renumbered(self):
        actual = from_snapshot("toplist-gapped.json")
        ranks = [2, 4, 8, 10, 12, 14, 16, 18, 20, 22]
        truth = [{"rank": rank, "gallery_id": 1000 + rank} for rank in ranks]
        self.reference.write_text(json.dumps(truth), encoding="utf-8")
        self.assertEqual(self.submit(actual, self.reference), {"correct": 1})
        self.assertEqual(self.submit(self.valid, self.reference)["index"], 2)

    def test_empty_result_requires_a_real_empty_array(self):
        self.reference.write_text("[]", encoding="utf-8")
        self.assertEqual(self.score(reference=self.reference)["reason"], "missing_file")
        self.assertEqual(self.submit([], self.reference), {"correct": 1})
        self.assertEqual(self.submit(self.valid, self.reference)["reason"], "wrong_count")

    def test_bad_json_and_duplicate_keys(self):
        for raw in (b"", b"\xff", b"[", b'[{"rank":2,"rank":2,"gallery_id":1002}]'):
            with self.subTest(raw=raw):
                self.answer.write_bytes(raw)
                self.assertEqual(self.score(), {"correct": 0, "reason": "invalid_json"})

    def test_schema_and_value_errors(self):
        rows = self.valid
        first, second, *rest = rows
        cases = [
            ({"items": rows}, "expected_array"),
            ([None], "invalid_fields"),
            ([{"rank": 2}], "invalid_fields"),
            ([first | {"extra": 1}], "invalid_fields"),
            ([first | {"rank": True}], "invalid_integer"),
            ([first | {"rank": 2.0}], "invalid_integer"),
            ([first | {"gallery_id": "1002"}], "invalid_integer"),
            ([first | {"gallery_id": 0}], "out_of_range"),
            ([first, first, *rest], "duplicate"),
            ([first, second | {"gallery_id": 1002}, *rest], "duplicate"),
            ([first, second | {"rank": 2}, *rest], "duplicate"),
            ([second, first, *rest], "wrong_order"),
            ([row | {"rank": n} for n, row in enumerate(rows, 1)], "wrong_rank"),
            ([first | {"gallery_id": 1234}, second, *rest], "wrong_gallery_id"),
            ([*rows, {"rank": 22, "gallery_id": 1022}], "wrong_count"),
        ]
        for submitted, reason in cases:
            with self.subTest(submitted=submitted):
                result = self.submit(submitted)
                self.assertEqual(result["correct"], 0)
                self.assertEqual(result["reason"], reason)

    def test_grading_failures_are_not_agent_errors(self):
        for raw in (None, "{", '[{"rank": 1}]'):
            with self.subTest(raw=raw):
                if raw is not None:
                    self.reference.write_text(raw, encoding="utf-8")
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    self.submit(self.valid, self.reference)
                self.assertEqual(error.exception.stdout, b"")
                self.assertIn(b"grading failed", error.exception.stderr)
