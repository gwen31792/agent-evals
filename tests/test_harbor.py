"""Exercise the T03 handoff locally. No Harbor installation or daemon required."""

import json
import os
import shutil
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.questions import TEMPLATE, dates
from experiments.reference import Reference

CONFIG = tomllib.loads((TEMPLATE / "task.toml").read_text())
COLLECT = CONFIG["verifier"]["collect"][0]["command"]


def grading(code="t03"):
    # Small in-memory rows used by verifier tests only. No HTTP service.
    boards = {d: [{"rank": 10 - i, "gallery_id": 42, "gallery_type": "Manga", "tags": ["l:chinese"]}]
              for i, d in enumerate(dates(code))}
    return Reference(code, boards, "2026-12-30T00:00:00+00:00")


def write_json(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def verify(app, output, ref=None):
    tests = app.parent / "verification"
    if not tests.exists():
        shutil.copytree(TEMPLATE / "tests", tests)
    (tests / "expected.json").write_bytes((ref or grading()).truth)
    return subprocess.run(
        [tests / "test.sh", app, output],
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
