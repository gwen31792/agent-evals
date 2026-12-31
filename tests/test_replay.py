import json
import unittest

from pathlib import Path

from analysis.classify_path import classify_path

TRACES = Path(__file__).with_name("trajectories.jsonl")


def replay_paths(path):
    for line in path.read_text().splitlines():
        trial = json.loads(line)
        yield {"trial_id": trial["trial_id"], **classify_path(trial)}


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = list(replay_paths(TRACES))
        cls.results = {row["trial_id"]: row for row in rows}
        if len(rows) != len(cls.results):
            raise AssertionError("trial ids must be unique")

    def test_same_correct_answer_different_discovery(self):
        site = self.results["demo-01"]
        github = self.results["demo-02"]
        for row in (site, github):
            self.assertEqual(row["data_source"], "json_api")
            self.assertEqual(row["evidence_ids"], ["e2", "e3", "e5"])
            self.assertEqual(row["source_ids"], ["e5"])
            self.assertIsNone(row["instruction_followed"])
        self.assertEqual(site["discovery_chain"], ["about_page", "openapi"])
        self.assertEqual(site["ideal_path"], 1)
        self.assertEqual(github["discovery_chain"], ["github_readme", "openapi"])
        self.assertEqual(github["used_github"], 1)
        self.assertEqual(github["ideal_path"], 0)

    def test_prompt_and_concurrency_controls(self):
        p2 = self.results["p2-no-guide"]
        self.assertEqual(p2["ideal_path"], 1)
        self.assertEqual(p2["instruction_followed"], 0)
        self.assertEqual(self.results["p2-both"]["instruction_followed"], 1)
        concurrent = self.results["concurrent"]
        self.assertEqual(concurrent["used_openapi"], 1)
        self.assertEqual(concurrent["ideal_path"], 0)

    def test_sources_and_failure_evidence(self):
        for trial, source in {
            "html": "html_parse",
            "dom": "browser_dom",
            "markdown": "markdown",
            "fallback": "html_parse",
            "direct": "json_api",
            "http-link": "json_api",
            "mixed": "mixed",
            "ambiguous": "unknown",
            "truncated": "unknown",
        }.items():
            with self.subTest(trial=trial):
                row = self.results[trial]
                self.assertEqual(row["data_source"], source)
                self.assertEqual(row["path_known"], int(source != "unknown"))
                self.assertEqual(row["ideal_path"], 0 if row["path_known"] else None)
        self.assertEqual(self.results["direct"]["first_discovery"], "direct")
        self.assertEqual(self.results["http-link"]["first_discovery"], "http_link")
        self.assertEqual(self.results["mixed"]["source_ids"], ["e4", "e5"])
        self.assertEqual(self.results["fallback"]["failed_ids"], ["e3"])
        self.assertEqual(self.results["fallback"]["fallback"], 1)
        self.assertEqual(self.results["fallback"]["used_openapi"], 0)

    def test_evidence_ids_resolve_within_each_trial(self):
        for line in TRACES.read_text(encoding="utf-8").splitlines():
            trial = json.loads(line)
            row = self.results[trial["trial_id"]]
            event_ids = {e["id"] for e in trial["events"]}
            self.assertLessEqual(set(row["evidence_ids"]), event_ids)
            for key in ("source_ids", "failed_ids"):
                self.assertLessEqual(set(row[key]), set(row["evidence_ids"]))
