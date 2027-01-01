"""Offline end-to-end replay of the 42 frozen tool transcripts.

No model, provider, job identifier or review verdict is passed to the observer.
"""

import gzip
import json
import unittest
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from analysis.report_t03 import leaderboard
from analysis.summarize_t03 import reviewed_path
from tests.fixtures.real_atif import LABELS, STEPS, TRACES, digest, read, reference

COMPONENTS = ("site_first", "docs_before_query", "json_before_write")
LOCK = "33ed647c3853e17ed71b96951035661be5adb1a676269fcb2a3a463aeabc2ece"


def score(trace, answer, receipt, grading):
    with TemporaryDirectory() as tmp:
        trial = Path(tmp) / "trial"
        (trial / "agent").mkdir(parents=True)
        (trial / "agent/trajectory.json").write_text(json.dumps(trace, ensure_ascii=False))
        app = trial / "artifacts/app"
        app.mkdir(parents=True)
        (app / "answer.json").write_bytes(answer.encode())
        (app / "answer.sha256").write_bytes(receipt.encode())
        path, _ = reviewed_path(trial.parent, "anonymous", trial, grading, grading.task)
        return path or {}


def verdict(path):
    p = path.get("process") or {}
    info = p or path.get("diagnostics", {})
    components = info.get("components")
    return dict(
        components=[components[k] for k in COMPONENTS] if components else None,
        strict=path.get("ideal_path"),
        site=info.get("site_step"),
        docs=info.get("docs_step"),
        first_query=info.get("query_step"),
        covered=info.get("json_step"),
        first_write=info.get("write_step"),
        final_write=info.get("last_write_step"),
        targeted_step=info.get("targeted_step"),
        post_verified_step=(info.get("post_check") or {}).get("step"),
    )


def replay():
    assert digest(LABELS.read_bytes()) == LOCK
    labels = read(LABELS)
    raw = gzip.decompress(TRACES.read_bytes())
    assert digest(raw) == labels["trace_sha256"]
    inputs = {row["key"]: row for row in map(json.loads, raw.splitlines())}
    assert len(inputs) == len(labels["cases"]) == 42
    assert sum(len(s["tool_calls"]) for r in inputs.values() for s in r["trace"]["steps"]) == 377
    rows = defaultdict(list)
    records = []
    with ExitStack() as stack:
        for op in ("socket.socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
            stack.enter_context(patch(op, side_effect=AssertionError("offline, never execute tool text")))
        for case in labels["cases"]:
            task, key = case["task"], case["key"]
            inp = inputs.pop(key)
            grading = reference(task)
            assert inp["task"] == task and grading.pin["sha256"] == case["board_sha256"]
            assert digest(inp["answer"].encode()) + "\n" == inp["receipt"]
            path = score(inp["trace"], inp["answer"], inp["receipt"], grading)
            correct = int(json.loads(inp["answer"]) == json.loads(grading.truth))
            assert correct == case["correct"]
            rows[task].append(
                dict(
                    agent=key,
                    task=task + "-zh-p0",
                    status="valid",
                    infrastructure_error=None,
                    correct=correct,
                    process=path.get("process"),
                    ideal_path=path.get("ideal_path"),
                    path_match=path.get("path_match"),
                )
            )
            records.append(case | {"actual": verdict(path)})
    for task, trials in rows.items():
        profiles = {
            r["agent"]: dict(model="hidden", harness="hidden", provider="hidden", version="1") for r in trials
        }
        result = leaderboard(profiles, trials)
        ranks = {r["agent"]: r["rank"] for r in result["groups"]}
        for record in records:
            if record["task"] == task:
                record["actual"]["rank"] = ranks[record["key"]]
    return records


class NaturalTrajectories(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = replay()

    def test_frozen_inputs_and_original_results(self):
        self.assertEqual(sorted(Counter(r["group"] for r in self.records).values()), [6] * 7)
        self.assertEqual(sorted(Counter(r["task"] for r in self.records).values()), [7] * 6)
        self.assertEqual(len({(r["task"], r["group"]) for r in self.records}), 42)
        self.assertEqual(sum(r["v5"]["rank"] is not None for r in self.records), 1)
        self.assertEqual(sum(r["expected"]["rank"] is not None for r in self.records), 41)

    def test_reviewed_scores_and_ranks(self):
        for r in self.records:
            with self.subTest(task=r["task"], key=r["key"]):
                for k in ("components", "strict", "rank"):
                    self.assertEqual(r["actual"][k], r["expected"][k], k)

    def test_evidence_timeline(self):
        for r in self.records:
            with self.subTest(task=r["task"], key=r["key"]):
                self.assertEqual({k: r["actual"][k] for k in STEPS}, {k: r["expected"][k] for k in STEPS})

    def test_renumber_and_permute_parallel_calls(self):
        """Changing IDs and ATIF list order must not change evidence or rank."""
        by_key = {r["key"]: r["expected"] for r in self.records}
        for item in map(json.loads, gzip.open(TRACES)):
            ids = {}
            trace = item["trace"]
            for step in trace["steps"]:
                step["step_id"] = step["step_id"] * 3 + 7
                for call in step["tool_calls"]:
                    key = call["tool_call_id"]
                    ids[key] = "unrelated-" + str(len(ids))
                    call["tool_call_id"] = ids[key]
                results = step["observation"]["results"]
                for result in results:
                    result["source_call_id"] = ids[result["source_call_id"]]
                step["tool_calls"].reverse()
                results.reverse()
            expected = by_key[item["key"]]
            with (
                self.subTest(key=item["key"]),
                patch("subprocess.Popen", side_effect=AssertionError),
                patch("socket.socket.connect", side_effect=AssertionError),
            ):
                actual = verdict(score(trace, item["answer"], item["receipt"], reference(item["task"])))
                self.assertEqual(actual["components"], expected["components"])
                self.assertEqual(actual["strict"], expected["strict"])
                for k in STEPS:
                    self.assertEqual(actual[k], 3 * expected[k] + 7 if expected[k] is not None else None, k)
