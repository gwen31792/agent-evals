import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from analysis.check_t03_job import SCORER


class AnswerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.answer = Path(temp.name) / "answer.json"
        self.reference = Path(temp.name) / "alternate.json"
        self.valid = [{"rank": 2, "gallery_id": 1002}, {"rank": 17, "gallery_id": 569}]
        self.expected = Path(temp.name) / "expected.json"
        self.expected.write_text(json.dumps(self.valid))

    def score(self, path=None, reference=None):
        command = [sys.executable, SCORER, path or self.answer]
        command.extend(["--expected", reference or self.expected])
        result = subprocess.run(command, capture_output=True, check=True)
        return json.loads(result.stdout)

    def submit(self, rows, reference=None):
        self.answer.write_text(json.dumps(rows), encoding="utf-8")
        return self.score(reference=reference)

    def test_exact_rows_including_gaps_and_original_ranks(self):
        self.assertEqual(self.submit(self.valid), {"correct": 1})
        self.assertEqual(self.submit(self.valid[:1]), {"correct": 0, "reason": "wrong_count"})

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
