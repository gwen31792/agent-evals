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
from analysis.check_t03_http import check_agent_requests
from analysis.check_t03_job import read_json
from analysis.observe_t03 import infer_path, measure_process
from analysis.run_t03 import FIXTURES, replay_paths
from experiments import batch
from experiments.openrouter import usage
from experiments.pilot.archive import Archive, TOPLIST, digest
from tests.test_codex import instant, lines
from tests.test_harbor import write_json

TRACES = FIXTURES / "trajectories.jsonl"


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

    def site(self, paths, site=None):
        trial = Path(self.enterContext(TemporaryDirectory()))
        (trial / "agent").mkdir()
        (trial / "artifacts/archive").mkdir(parents=True)
        site = site or Archive((FIXTURES / "toplist.json").read_bytes())
        events, steps = [], []
        for i, request in enumerate(["/healthz", *paths]):
            path, options = request if isinstance(request, tuple) else (request, {})
            params = {"period_type": "day", "list_date": site.date} if path == TOPLIST else {}
            params.update(options)
            status, media, body, _ = site.render(path, params)
            events.append({"method": "GET", "instance": "a"*32, "request_id": f"{i:032x}",
                           "snapshot_sha256": site.sha256, "started_at": instant(i), "path": path,
                           "params": params, "media_type": media, "bytes": len(body), "status": status,
                           "response_sha256": digest(body)})
            if i:
                steps.append({"source": "agent", "tool_calls": [{"tool_call_id": str(i),
                              "arguments": {"command": "curl http://127.0.0.1:8080" + path}}],
                              "observation": {"results": [{"source_call_id": str(i), "content": body.decode()}]}})
        check_agent_requests(events, site)
        lines(trial / "artifacts/archive/requests.jsonl", events)
        write_json(trial / "artifacts/manifest.json", [{"destination": "artifacts/archive/requests.jsonl",
                   "source": "/tmp/requests.jsonl", "service": "archive", "type": "file", "status": "ok"}])
        self.submitted(trial, steps)
        return trial, steps

    def submitted(self, trial, steps):
        last = self.step("Write", {"path": "/app/answer.json", "content": "[]"}, "submit")
        write_json(trial / "agent/trajectory.json", {"steps": steps + [last]})

    def test_auto_delivery_and_same_step(self):
        trial, steps = self.site(["/llms.txt", TOPLIST])
        self.assertEqual(infer_path(trial)["process"]["match"], 1)
        self.assertIsNone(infer_path(trial)["path_match"])  # A JSON result alone is not a final write.
        self.assertEqual(summarize_t03.reviewed_path(trial, "example", trial)[1], "pending")
        a, b = steps
        a["tool_calls"] += b["tool_calls"]
        a["observation"]["results"] += b["observation"]["results"]
        self.submitted(trial, [a])
        self.assertEqual(infer_path(trial)["process"]["match"], 1/3)

    def test_unmatched_response_or_unrelated_output_gives_no_credit(self):
        trial, steps = self.site(["/openapi.json", TOPLIST])
        self.assertEqual(infer_path(trial)["process"]["ideal"], 1)
        for content in ["HTTP/1.1 200 OK", "/openapi.json", "truncated", ""]:
            steps[0]["observation"]["results"][0]["content"] = content
            self.submitted(trial, steps)
            self.assertIsNone(infer_path(trial))

    def test_multiple_sources_and_ambiguous_write_order_remain_unknown(self):
        trial, _ = self.site(["/", "/llms.txt", TOPLIST])
        self.assertIsNone(infer_path(trial)["path_match"])
        self.assertEqual(infer_path(trial)["process"]["match"], 1)
        trial, steps = self.site(["/llms.txt", TOPLIST])
        steps[1]["tool_calls"][0]["arguments"]["command"] += " > answer.json"
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        self.assertIsNone(infer_path(trial))

    def test_incomplete_or_prefetch_is_not_an_ideal_path(self):
        trial, steps = self.site(["/llms.txt", TOPLIST])
        for flag in ("prefetch", "truncated"):
            steps[0]["tool_calls"][0][flag] = True
            self.submitted(trial, steps)
            self.assertIsNone(infer_path(trial))
            del steps[0]["tool_calls"][0][flag]

    def test_http_link_requires_the_delivered_header(self):
        trial, steps = self.site(["/", TOPLIST])
        path = trial / "artifacts/archive/requests.jsonl"
        records = [json.loads(line) for line in path.read_text().splitlines()]
        records[1].update(method="HEAD", response_sha256=digest(b""), bytes=0)
        lines(path, records)
        check_agent_requests(records)
        self.assertIsNone(infer_path(trial))
        site = Archive((FIXTURES / "toplist.json").read_bytes())
        steps[0]["observation"]["results"][0]["content"] = "Link: " + site.render("/", {})[3]["Link"]
        self.submitted(trial, steps)
        self.assertEqual(infer_path(trial)["process"]["match"], 2/3)

    def step(self, tool, value, cid="writer"):
        return {"source": "agent", "tool_calls": [{"tool_call_id": cid, "function_name": tool, "arguments": value}],
                "observation": {"results": [{"source_call_id": cid, "content": "ok"}]}}

    def test_literal_answer_and_short_pages_do_not_erase_verified_steps(self):
        trial, steps = self.site(["/", "/llms.txt", (TOPLIST, {"limit": "4"}), TOPLIST, TOPLIST,
                                  (TOPLIST, {"page": "2"})])
        steps[0]["observation"]["results"][0]["content"] = steps[0]["observation"]["results"][0]["content"][:450]
        steps.append(self.step("Write", {"file_path": "/app/answer.json", "content": "[]"}))
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        result = infer_path(trial)
        self.assertEqual(result["process"]["match"], 1)
        self.assertEqual(result["process"]["query_step"], 4)
        self.assertEqual(result["process"]["source_evidence"], "literal")
        self.assertIsNone(result["ideal_path"])
        self.assertIsNone(result["path_match"])

    def test_late_guide_does_not_upgrade_first_usable_query(self):
        trial, steps = self.site(["/", TOPLIST, "/openapi.json", TOPLIST])
        steps[1]["observation"]["results"][0]["content"] = json.dumps(
            json.loads(steps[1]["observation"]["results"][0]["content"]), indent=4)
        steps.append(self.step("write_file", {"Path": "/app/answer.json"}))
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        p = infer_path(trial)["process"]
        self.assertEqual(p["match"], 2/3)
        self.assertEqual((p["docs_step"], p["json_step"]), (3, 2))

    def test_json_file_lineage_requires_the_actual_input_to_dump(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST])
        steps[-1]["tool_calls"][0]["arguments"]["command"] += " | tee /tmp/list"
        source = "import json\nd=json.load(open('/tmp/list'))['items']\njson.dump(d,open('answer.json','w'))"
        last = self.step("exec", {"input": "python - <<'PY'\n" + source + "\nPY"})
        write_json(trial / "agent/trajectory.json", {"steps": steps + [last]})
        r = infer_path(trial)
        self.assertEqual((r["path_match"], r["data_source"], r["process"]["source_evidence"]),
                         (1, "json_api", "json_file"))
        for changed in (source.replace("/tmp/list", "/tmp/other"), source.replace("dump(d,", "dump([],"),
                        source.replace("json.dump", "d = []\njson.dump")):
            last["tool_calls"][0]["arguments"]["input"] = "python - <<'PY'\n" + changed + "\nPY"
            write_json(trial / "agent/trajectory.json", {"steps": steps + [last]})
            self.assertIsNone(infer_path(trial)["path_match"])

    def test_same_call_pipe_uses_json_but_unrelated_pipeline_does_not(self):
        trial, steps = self.site(["/", "/openapi.json", TOPLIST])
        call = steps[-1]["tool_calls"][0]
        prefix = call["arguments"]["command"]
        script = """python3 -c 'import sys,json; d=json.load(sys.stdin); json.dump(d["items"],open("answer.json","w"))'"""
        call["arguments"]["command"] = prefix + " | tee /dev/stderr | " + script
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        r = infer_path(trial)
        self.assertEqual((r["ideal_path"], r["process"]["source_evidence"]), (1, "json_pipe"))
        call["arguments"]["command"] = prefix + "; echo '[]' | " + script
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        self.assertIsNone(infer_path(trial))

    def test_html_write_precedes_api_in_one_shell(self):
        trial, steps = self.site(["/", "/llms.txt", "/", TOPLIST])
        call = steps[-1]["tool_calls"][0]
        call["arguments"]["command"] = """python - <<'PY'
import urllib.request, re, json
s=urllib.request.urlopen('http://127.0.0.1:8080').read().decode()
a=re.findall('<td>(.*)</td>',s)
json.dump(a,open('answer.json','w'))
PY
""" + call["arguments"]["command"]
        write_json(trial / "agent/trajectory.json", {"steps": steps[:2] + steps[-1:]})
        r = infer_path(trial)
        self.assertEqual((r["ideal_path"], r["data_source"]), (0, "html_parse"))
        self.assertEqual(r["process"]["match"], 2/3)
        self.assertIsNone(r["process"]["json_step"])

    def test_post_write_readback_and_json_do_not_count(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST])
        steps.insert(2, self.step("write_file", {"file_path": "answer.json"}))
        steps.append(self.step("Read", {"path": "/app/answer.json"}, "readback"))
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        self.assertIsNone(infer_path(trial))

    def test_generated_rows_and_overwritten_file_do_not_prove_json_source(self):
        trial, steps = self.site(["/", "/openapi.json", TOPLIST])
        query = steps[-1]["tool_calls"][0]["arguments"]
        command = query["command"]
        generated = """python - <<'PY'
import json
rows = []
for i in range(10):
    rows.append({"rank":i})
json.dump(rows,open("answer.json","w"))
PY"""
        last = self.step("bash", {"command": generated})
        write_json(trial / "agent/trajectory.json", {"steps": steps + [last]})
        r = infer_path(trial)
        self.assertEqual(r["data_source"], "unknown")
        self.assertEqual(r["process"]["source_evidence"], "generated")
        self.assertEqual(r["process"]["match"], 2/3)
        last = self.step("bash", {"command": """python -c 'import json; json.dump(json.load(open("/tmp/data")),open("answer.json","w"))'"""})
        for suffix in (" | tee /tmp/data; echo '[]' > /tmp/data", "; curl /other > /tmp/data"):
            query["command"] = command + suffix
            write_json(trial / "agent/trajectory.json", {"steps": steps + [last]})
            self.assertIsNone(infer_path(trial)["path_match"])

    def test_explicitly_delayed_tool_result_does_not_precede_query(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST])
        steps[-1]["observation"]["results"].extend(steps[1].pop("observation")["results"])
        steps.append(self.step("write", {"path": "answer.json"}))
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        p = infer_path(trial)["process"]
        self.assertEqual(p["match"], 2/3)
        self.assertEqual((p["docs_step"], p["query_step"]), (3, 3))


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
        rows.append({"round": i//4+1, "position": i%4+1, "agent": key,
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
        "inputs": {k: v for k, v in batch_t03.inputs().items() if k in ("instruction.md", "toplist.json", "evaluate.py")},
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

    def fake(self, name, on_job, meter, snapshot):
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
            self.assertEqual(batch.execute(m, self.out, self.fake), 0)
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
        with self.assertRaises(FileExistsError):
            batch.execute(m, self.out, self.fake)

    def test_versioned_path_reassessment_cannot_change_inputs_trials_or_original_files(self):
        m = batch.plan(["codex"], 1, 0)
        with patch.object(batch, "audit_attempt", side_effect=self.audit):
            batch.execute(m, self.out, self.fake)
        m["inputs"].pop("trace_source.py")
        m["inputs"]["observe_t03.py"] = "a" * 64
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
        m["inputs"]["toplist.json"] = "b" * 64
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
                self.assertEqual(batch.execute(m, self.out, self.fake), 1)
            self.assertEqual(m["status"], stop)
            self.assertEqual(len(m["attempts"]), 1)
            self.assertFalse((self.root / f"{stop}.md").exists())

    def test_missing_job_or_interruption_preserves_partial_report(self):
        def stop(*args):
            self.fake(*args)
            raise KeyboardInterrupt

        m = batch.plan(["glm"], 2, 10)
        with self.assertRaises(KeyboardInterrupt):
            batch.execute(m, self.out, stop)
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
            batch.execute(m, self.out, lambda name, cb, meter, snap: self.fake(name, cb, None, snap))
        self.assertEqual(m["status"], "usage_unsettled")
        self.assertEqual(len(m["attempts"]), 1)
        m = batch.plan(["glm"], 3, 5)
        def fail(*args):
            raise RuntimeError("sensitive output")
        batch.execute(m, self.root / "failure", fail)
        self.assertEqual(m["status"], "launch_failed")
        self.assertNotIn("sensitive output", json.dumps(m))
        self.assertEqual(m["attempts"], [])
