"""No live launchers, model credentials, Docker, outbound traffic or saved user Jobs."""

import importlib.util
import json
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from analysis import batch_t03, report_t03, summarize_t03
from analysis.check_t03_job import read_json
from analysis.observe_t03 import measure_process
from tests.test_replay import TRACES, replay_paths
from experiments import batch
from experiments.reference import digest
from experiments.openrouter import usage
from tests.test_harbor import grading, write_json


class PathMatchTests(unittest.TestCase):
    def test_three_independent_components_and_unknown(self):
        paths = {r["trial_id"]: r for r in replay_paths(TRACES)}
        for name, value in {"demo-01": 1, "demo-02": 2/3, "http-link": 2/3, "direct": 1/3,
                            "html": 0, "truncated": None, "ambiguous": None}.items():
            self.assertEqual(paths[name]["path_match"], value, name)
        for p in paths.values():
            if p["path_known"]:
                self.assertEqual(p["ideal_path"], int(p["path_match"] == 1))
                self.assertEqual(sum(p["path_components"].values()) / 3, p["path_match"])
            else:
                self.assertIsNone(p["path_components"])
        selected = [paths[k] | {"infrastructure_error": None, "correct": 0}
                    for k in ("demo-01", "direct", "html", "ambiguous")]
        stats = summarize_t03.summarize(selected)
        self.assertEqual(stats["paths"]["ideal_path_rate"], 1/3)
        self.assertEqual(stats["paths"]["path_coverage"], 3/4)
        self.assertAlmostEqual(stats["paths"]["mean_path_match"], 4/9)
        self.assertEqual(stats["answers"]["accuracy"], 0)

def sample():
    paths = {r["trial_id"]: r for r in replay_paths(TRACES)}
    observations = {t["trial_id"]: measure_process(t["events"], source_kind="review")
                    for t in map(json.loads, TRACES.read_text().splitlines()) if t["complete"]}
    agents = {key: {"model": "示例" + key, "provider": "demo", "harness": "CLI", "version": "1.0"}
              for key in ("甲", "乙", "丙", "丁")}
    rows = []
    for i, (key, score, trace) in enumerate([
        ("乙", 1, "html"), ("甲", 1, "demo-01"), ("丙", 0, "direct"), ("丁", None, None),
        ("甲", 0, "demo-01"), ("丁", None, None), ("乙", 1, "truncated"), ("丙", 1, "http-link"),
    ]):
        path = paths.get(trace, {})
        rows.append({"task": "t03-zh-p0", "round": i//4+1, "position": i%4+1, "agent": key,
                     "job_id": f"J{i}", "trial_id": f"T{i}", "correct": score,
                     "infrastructure_error": "transfer_failed" if score is None else None,
                     "diagnosis": "wrong_rank" if score == 0 else None,
                     "process": observations.get(trace),
                     "status": "excluded" if score is None else "valid", "ideal_path": path.get("ideal_path"),
                     "path_match": path.get("path_match"), "path_status": "known" if path.get("path_known") else "unknown",
                     "agent_seconds": 10 + i if trace else None, "trial_seconds": 72 + i, "setup_seconds": 40 + i,
                     "probe_seconds": 3, "verifier_seconds": 4 if trace else None,
                     "input_tokens": 14000+i*100 if trace else None, "output_tokens": 350 if trace else None,
                     "cached_tokens": 4000 if trace else None, "usage_delta_usd": 0.03 if i in (0, 1, 3) else None,
                     "estimated_usd": 0.02 if trace else None})
    return agents, rows


def example_report():
    agents, rows = sample()
    manifest = {
        "mode": "example", "batch_id": "DEMO", "status": "complete", "rounds": 2, "timeout_sec": 300,
        "budget_usd": None, "seed": 42,
        "inputs": {k: v for k, v in batch_t03.inputs().items() if k in ("instruction.md", "questions.py", "evaluate.py")},
    }
    return report_t03.markdown(report_t03.leaderboard(agents, rows), rows, manifest)


class TableTests(unittest.TestCase):
    def test_example_uses_the_actual_report_template(self):
        sample_path = Path(__file__).resolve().parents[1] / "docs/t03-report-example.md"
        self.assertEqual(sample_path.read_text(encoding="utf-8"), example_report())

    def test_ranking_ties_unknowns_coverage_and_separate_costs(self):
        agents, rows = sample()
        result = report_t03.leaderboard(agents, rows)
        self.assertEqual([(r["agent"], r["rank"]) for r in result["groups"]],
                         [("甲", 1), ("丙", 2), ("乙", None), ("丁", None)])
        top, _, third, last = result["groups"]
        self.assertEqual(top["process"]["mean_path_match"], 1)
        self.assertEqual(third["paths"]["path_coverage"], 0.5)
        self.assertEqual(third["paths"]["mean_path_match"], 0)
        self.assertIsNone(last["paths"]["ideal_path_rate"])
        self.assertIsNone(last["paths"]["mean_path_match"])
        self.assertIsNone(last["answers"]["accuracy"])
        self.assertEqual(result["total"]["all_costs"]["usage_delta_usd"]["sum"], 0.09)
        self.assertEqual(result["total"]["metrics"]["usage_delta_usd"]["count"], 2)
        self.assertEqual(result["total"]["metrics"]["usage_delta_usd"]["mean"], 0.03)
        self.assertEqual(result["total"]["metrics"]["estimated_usd"]["sum"], 0.12)
        text = report_t03.markdown(result, rows)
        self.assertIn("暂无有效成绩", text)
        self.assertIn("$0.09 (3/8)", text)
        self.assertIn("0.0%–50.0% | 0/1 | 0/1 | 0/1 | 0/1 | 1/2", text)
        self.assertNotIn("None", text)

    def test_only_complete_evidence_is_ranked_and_answer_scores_do_not_break_ties(self):
        agents, rows = sample()
        for r in rows:
            if r["agent"] == "乙" and r["process"]:
                r["process"] = rows[1]["process"]
        result = report_t03.leaderboard(agents, rows)
        self.assertEqual([r["rank"] for r in result["groups"]], [1, 2, None, None])
        self.assertEqual(result["groups"][2]["process"]["score_bounds"], [.5, 1])
        rows[6]["process"] = rows[1]["process"]
        result = report_t03.leaderboard(agents, rows)
        self.assertEqual([r["rank"] for r in result["groups"]], [1, 1, 3, None])
        for r in rows:
            if r["status"] == "valid":
                r["correct"] = 1 - r["correct"]
        changed = report_t03.leaderboard(agents, rows)
        self.assertEqual([(r["agent"], r["rank"], r["process"]) for r in changed["groups"]],
                         [(r["agent"], r["rank"], r["process"]) for r in result["groups"]])

    def test_duplicate_id_and_bad_numeric_values_fail(self):
        agents, rows = sample()
        for changed in ({"trial_id": "T0"}, {"job_id": "J0"}, {"estimated_usd": float("nan")},
                        {"input_tokens": -12}, {"correct": True}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                report_t03.leaderboard(agents, rows[:-1] + [rows[-1] | changed])

    def test_offline_markdown_selection(self):
        agents, rows = sample()
        trials = [r | agents[r["agent"]] for r in rows]
        with (patch.object(summarize_t03, "read_trial", side_effect=trials),
              patch("sys.argv", ["summary", "--markdown", *[r["job_id"] for r in rows]]),
              redirect_stdout(StringIO()) as output):
            summarize_t03.main()
        self.assertIn("仅含指定的 Job", output.getvalue())
        self.assertIn("平均吻合度", output.getvalue())


class UsageTests(unittest.TestCase):
    def test_delay_no_change_rollback_and_unavailable(self):
        with patch.object(usage.time, "sleep"):
            for values, expected in [([1, 2, 2, 3, 3, 3], 3), ([1]*8, None), ([3, 2], None), ([None], None)]:
                with self.subTest(values=values), patch.object(usage, "current_usage", side_effect=values):
                    self.assertEqual(usage.settled_usage("fixture", 1), expected)

    def test_usage_only_and_no_redirect(self):
        with patch.object(usage, "HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"data":{"usage":0.123456789,"usage_daily":22}}'
            self.assertEqual(usage.current_usage("fixture"), Decimal("0.123456789"))
            response.status = 301
            self.assertIsNone(usage.current_usage("fixture"))
            self.assertEqual(connect.return_value.request.call_count, 2)

    def test_temporary_baseline_and_intervening_traffic(self):
        meter = usage.Meter()
        auth = Path(self.enterContext(TemporaryDirectory())) / "token"
        path = auth.with_name("usage")
        meter.prepare(auth)
        with patch.object(usage, "current_usage", return_value=Decimal("20.00")):
            usage.begin(path, "fixture")
            with patch.object(usage, "settled_usage", return_value=Decimal("20.01")):
                meter.finish(auth, "fixture")
            self.assertEqual(meter.delta, 0.01)
            meter.prepare(auth)
            with self.assertRaises(RuntimeError):
                usage.begin(path, "fixture")


@unittest.skipUnless(importlib.util.find_spec("yaml"), "requires optional Harbor dependencies")
class BatchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.out = self.root / "output"
        self.enterContext(patch.object(batch_t03, "JOBS", self.root))
        self.enterContext(patch.object(batch, "launch", side_effect=AssertionError("live launch")))
        self.enterContext(patch.object(usage, "HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(redirect_stdout(StringIO()))
        self.sequence = []

    def test_concurrent_batch_refused_and_lock_released(self):
        with batch.serial_batch(self.root):
            with self.assertRaises(SystemExit), batch.serial_batch(self.root):
                self.fail("second batch entered")
        with batch.serial_batch(self.root):
            self.assertEqual(self.sequence, [])

    def test_default_plan_no_writes_no_keys(self):
        with (patch("experiments.native.local_key", side_effect=AssertionError),
              patch.object(batch, "execute") as execute, redirect_stdout(StringIO()) as output):
            self.assertEqual(batch.main(["--rounds", "5", "--seed", "8"]), 0)
            execute.assert_not_called()
        m = json.loads(output.getvalue())
        self.assertEqual(len(list(batch_t03.schedule(m))), 35)
        self.assertEqual(m["order"], batch.plan(list(batch.AGENTS), 5, 8)["order"])
        self.assertEqual(m["concurrency"], 1)
        self.assertIs(m["measure_openrouter"], True)
        with self.assertRaises(ValueError):
            batch_t03.replay(m)

    def test_measurement_flags_in_dry_run_do_not_query_usage(self):
        for flag, enabled in (("--measure-openrouter", True), ("--no-measure-openrouter", False)):
            with (self.subTest(flag=flag), redirect_stdout(StringIO()) as output,
                  patch("experiments.native.local_key", side_effect=AssertionError),
                  patch.object(usage, "current_usage", side_effect=AssertionError)):
                self.assertEqual(batch.main(["--rounds", "1", "--agents", "kimi", "--dry-run", flag]), 0)
                self.assertIs(json.loads(output.getvalue())["measure_openrouter"], enabled)

    def test_refuse_bad_scope_before_launch(self):
        for args in ([], ["--rounds", "0"], ["--rounds", "-3"], ["--rounds", "1", "--budget-usd", "nan"],
                     ["--rounds", "2", "--concurrency", "2"], ["--rounds", "1", "--agents", "glm", "glm"],
                     ["--rounds", "2", "--run", "--dry-run"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), patch("sys.stderr"):
                batch.main(args)

    def execute(self, m, path, fn):
        return batch.execute(m, path, fn, grading=grading())

    def fake(self, name, on_job, meter, reference):
        i = len(self.sequence)
        job = self.root / f"t03-{name}-20260101T000000Z-{i:08x}"
        on_job(job)
        self.assertEqual(len(read_json(self.out / "manifest.json")["attempts"]), i+1)
        self.sequence.append(name)
        if meter is not None:
            self.assertNotEqual(name, "codex")
            meter.delta = .01
        return 0

    def audit(self, attempt, config):
        i = attempt["job"][-8:]
        return {**attempt, **config, "job_id": "job-"+i, "trial_id": "trial-"+i, "infrastructure_error": None,
                "correct": int(i[-1] != "0"), "status": "valid", "ideal_path": 1, "path_match": 1,
                "estimated_usd": .2, "path_status": "auto"}

    def test_serial_rounds_and_offline_replay(self):
        m = batch.plan(["codex", "kimi", "deepseek"], 3, 5)
        with patch.object(batch, "audit_attempt", side_effect=self.audit):
            self.assertEqual(self.execute(m, self.out, self.fake), 0)
        self.assertEqual(self.sequence, sum(m["order"], []))
        for attempt in m["attempts"]:
            if attempt["agent"] == "codex":
                self.assertNotIn("usage_delta_usd", attempt)
            else:
                self.assertEqual(attempt["usage_delta_usd"], .01)
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"manifest.json", "report.md", "summary.json", "trials.jsonl"})
        self.assertEqual(read_json(self.out / "summary.json")["total"]["answers"]["correct"], 8)
        original = (self.out / "report.md").read_bytes()
        self.assertEqual((self.root / "output.md").read_bytes(), original)
        with patch.object(batch_t03, "audit_attempt", side_effect=self.audit):
            rows = batch_t03.replay(read_json(self.out / "manifest.json"))
            report_t03.write_report(self.out, m, rows)
            self.assertEqual((self.out / "report.md").read_bytes(), original)
            m["attempts"][1] = m["attempts"][0]
            with self.assertRaises(ValueError):
                batch_t03.replay(m)
        with self.assertRaises(ValueError):
            self.execute(m, self.out, self.fake)

    def test_versioned_path_reassessment_cannot_change_inputs_trials_or_original_files(self):
        m = batch.plan(["codex"], 1, 0)
        with patch.object(batch, "audit_attempt", side_effect=self.audit):
            self.execute(m, self.out, self.fake)
        m["inputs"].pop("trace_source.py")
        m["inputs"].pop("trace_pages.py")
        m["inputs"].pop("trace_flow.py")
        m["inputs"].pop("trace_shell.py")
        m["inputs"].pop("trace_conditions.py")
        m["path_metric"] = "production-atif-v1"
        m["inputs"]["observe_t03.py"] = "a" * 64
        m["inputs"]["classify_path.py"] = "b" * 64
        write_json(self.out / "manifest.json", m)
        original = {p.name: p.read_bytes() for p in self.out.iterdir()}
        copy = self.root / "v2"
        with patch.object(batch_t03, "audit_attempt", side_effect=self.audit):
            with self.assertRaises(ValueError):
                batch_t03.replay(m)
            batch_t03.reassess(self.out, copy)
            self.assertEqual(original, {p.name: p.read_bytes() for p in self.out.iterdir()})
            self.assertEqual((self.root / "output.md").read_bytes(), original["report.md"])
            self.assertFalse((self.root / "v2.md").exists())
            second = read_json(copy / "manifest.json")
            self.assertEqual(second["path_metric"], "production-atif-v7")
            self.assertEqual(second["original_inputs"], m["inputs"])
            self.assertEqual(second["original_manifest_sha256"], digest(original["manifest.json"]))
            self.assertEqual(len(batch_t03.replay(second)), 1)
            with self.assertRaises(FileExistsError):
                batch_t03.reassess(self.out, copy)
        def changed_score(attempt, config):
            return self.audit(attempt, config) | {"correct": 1}
        with patch.object(batch_t03, "audit_attempt", side_effect=changed_score):
            with self.assertRaisesRegex(ValueError, "changed correct"):
                batch_t03.reassess(self.out, self.root / "bad")
        m["inputs"]["questions.py"] = "b" * 64
        write_json(self.out / "manifest.json", m)
        with self.assertRaisesRegex(ValueError, "unchanged task"):
            batch_t03.reassess(self.out, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())

    def test_stop_before_next_job_when_budget_reached_or_missing(self):
        for price, stop in ((.2, "budget_reached"), (None, "cost_unknown")):
            self.sequence.clear()
            self.out = self.root / stop
            m = batch.plan(["codex"], 4, 2, budget_usd=.15)
            with patch.object(batch, "audit_attempt", side_effect=lambda a, c: self.audit(a, c) | {"estimated_usd": price}):
                self.assertEqual(self.execute(m, self.out, self.fake), 1)
            self.assertEqual(m["status"], stop)
            self.assertEqual(len(m["attempts"]), 1)
            self.assertFalse((self.root / f"{stop}.md").exists())

    def test_missing_job_or_interruption_preserves_partial_report(self):
        def stop(*args):
            self.fake(*args)
            raise KeyboardInterrupt

        m = batch.plan(["glm"], 2, 10)
        with self.assertRaises(KeyboardInterrupt):
            self.execute(m, self.out, stop)
        self.assertEqual(m["status"], "interrupted")
        self.assertTrue((self.out / "report.md").is_file())
        self.assertFalse((self.root / "output.md").exists())
        result = read_json(self.out / "summary.json")
        self.assertEqual(result["total"]["pending"], 1)
        self.assertIsNone(result["groups"][0]["rank"])
        self.assertEqual(len(batch_t03.replay(m)), 1)

    def test_unsettled_measurement_and_launch_failure_never_retry(self):
        m = batch.plan(["kimi"], 3, 5)
        with patch.object(batch, "audit_attempt", side_effect=self.audit):
            self.execute(m, self.out, lambda name, cb, meter, snap: self.fake(name, cb, None, snap))
        self.assertEqual(m["status"], "usage_unsettled")
        self.assertEqual(len(m["attempts"]), 1)
        m = batch.plan(["glm"], 3, 5)
        def fail(*args):
            raise RuntimeError("sensitive output")
        self.execute(m, self.root / "failure", fail)
        self.assertEqual(m["status"], "launch_failed")
        self.assertNotIn("sensitive output", json.dumps(m))
        self.assertEqual(m["attempts"], [])
