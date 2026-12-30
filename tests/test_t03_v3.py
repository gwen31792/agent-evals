"""Offline adversarial checks for the path audit, including generated round tasks."""

import importlib.util
import json
import subprocess
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from analysis import batch_t03
from analysis.check_t03_job import check_artifacts
from analysis.observe_t03 import infer_path, target_pairs
from analysis.trace_source import post_comparison
from experiments import batch, snapshots
from experiments.pilot.archive import TOPLIST
from tests import test_batch
from tests.test_harbor import COLLECT, write_json


class AttributionTests(unittest.TestCase):
    site = test_batch.PathMatchTests.site
    step = test_batch.PathMatchTests.step
    submitted = test_batch.PathMatchTests.submitted

    def test_coverage_uses_exact_rows_not_count(self):
        tag = {"tag": "l:chinese"}
        trial, _ = self.site(["/", "/llms.txt", (TOPLIST, tag | {"rank_from": "3"})])
        p = infer_path(trial)["process"]
        self.assertEqual(p["match"], 2/3)
        self.assertIsNone(p["json_step"])
        self.assertIsNone(p["targeted_step"])

    def test_duplicate_pages_do_not_double_count_and_late_page_completes_union(self):
        page = {"tag": "l:chinese", "limit": "5"}
        path = ["/", "/llms.txt", (TOPLIST, page), (TOPLIST, page)]
        trial, _ = self.site(path)
        self.assertEqual(infer_path(trial)["process"]["match"], 2/3)
        trial, _ = self.site(path + [(TOPLIST, page | {"page": "2"})])
        p = infer_path(trial)["process"]
        self.assertEqual((p["match"], p["query_step"], p["targeted_step"]), (1, 5, 5))
        self.assertEqual(list(p["coverage_chains"].values()), [[f"{n:032x}" for n in (3, 5)]])
        trial, _ = self.site(path + [(TOPLIST, page | {"rank_from": "11"})])
        self.assertIsNone(infer_path(trial)["process"]["json_step"])

    def test_new_population_needs_later_pages_and_rejects_the_legacy_snapshot(self):
        site = snapshots.from_pin(snapshots.rounds(0, 1)[0]).archive()
        first, _ = self.site(["/", "/llms.txt", TOPLIST], site=site)
        self.assertEqual(infer_path(first, site)["process"]["match"], 2/3)
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            infer_path(first)
        pages = [(TOPLIST, {"page": str(i)}) for i in range(1, 5)]
        trial, _ = self.site(["/", "/llms.txt", *pages], site=site)
        p = infer_path(trial, site)["process"]
        self.assertEqual(p["match"], 1)
        self.assertGreater(p["json_step"], 3)
        self.assertIsNone(p["targeted_step"])
        direct, _ = self.site(["/", "/llms.txt", (TOPLIST, {"tag": "l:chinese", "limit": "10"})], site=site)
        self.assertEqual(infer_path(direct, site)["process"]["targeted_step"], 3)

    def test_page_headers_bound_to_correct_call(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST, ("/", {"page": "2"})])
        steps[-1]["tool_calls"][0]["arguments"]["command"] += "?page=2"
        self.submitted(trial, steps)
        p = infer_path(trial)["process"]
        self.assertEqual([e["step"] for e in p["evidence"] if e["target"] == "html_head"], [1, 4])

    def test_post_write_failures_and_github_text_do_not_remove_a_scored_trial(self):
        trial, steps = self.site(["/", TOPLIST, "/llms.txt"])
        write = self.step("Write", {"path": "answer.json", "content": "[]"})
        error = self.step("bash", {"command": "echo github.com"}, "post-error")
        error["observation"]["results"][0]["is_error"] = True
        write_json(trial / "agent/trajectory.json", {"steps": steps + [write, error]})
        self.assertEqual(infer_path(trial)["process"]["match"], 2/3)
        error["tool_calls"][0]["arguments"]["command"] = "test -f /tmp/nonexistent"
        self.submitted(trial, [error] + steps)
        self.assertEqual(infer_path(trial)["process"]["match"], 2/3)

    def test_earliest_submission_boundary_and_mode_keyword(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST])
        self.assertIsNone(self.score(trial, steps))
        for mode in ("'w'", "mode='w'", 'mode = "wb"'):
            cmd = f"python3 - <<'PY'\nopen('answer.json', {mode})\nPY"
            first = self.step("bash", {"command": cmd}, "first")
            self.submitted(trial, [*steps[:-1], first, steps[-1]])
            self.assertIsNone(infer_path(trial))
        self.submitted(trial, steps + [self.step("write", {"path": "answer.json"}, "first")])
        self.assertEqual(infer_path(trial)["process"]["match"], 1)

    def score(self, trial, steps):
        write_json(trial / "agent/trajectory.json", {"steps": steps})
        return infer_path(trial)

    def test_inert_dependencies_do_not_prove_api_use(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST])
        steps[-1]["tool_calls"][0]["arguments"]["command"] += " | tee /tmp/data"
        for expr in ("fixed + d['items'][:0]", "fixed + 0*d['items']", "fixed + d['items'][5:5]"):
            code = "import json\nd=json.load(open('/tmp/data'))\nfixed=[{}]\n"
            code += f"json.dump({expr}, open('answer.json', mode='w'))"
            write = self.step("bash", {"command": f"python - <<'PY'\n{code}\nPY"})
            result = self.score(trial, steps + [write])
            self.assertEqual(result["process"]["final_source"], "inert")
            self.assertEqual(result["process"]["match"], 2/3)
            self.assertIsNone(result["path_match"])

    def test_silent_redirect_requires_a_matching_consumer_and_query(self):
        trial, steps = self.site(["/", "/openapi.json", TOPLIST])
        query = urlencode({"period_type": "day", "list_date": "2026-12-01"})
        request = f"http://127.0.0.1:8080{TOPLIST}?{query}"
        steps[-1]["observation"]["results"][0]["content"] = ""
        cmd = steps[-1]["tool_calls"][0]["arguments"]
        cmd["command"] = "curl -s '" + request + "' > /tmp/data"
        read = """python - <<'PY'
import json
from pathlib import Path
rows = json.loads(Path('/tmp/data').read_text())['items']
json.dump(rows, open('answer.json', mode='w'))
PY"""
        write = self.step("bash", {"command": read})
        result = self.score(trial, steps + [write])
        self.assertEqual(result["path_match"], 1)
        self.assertEqual(result["process"]["final_source"], "json_api")
        cmd["command"] = cmd["command"].replace("day", "month")
        self.assertIsNone(self.score(trial, steps + [write]))

    def test_json_exposure_cannot_override_proven_html_write(self):
        trial, steps = self.site(["/", "/llms.txt", TOPLIST, "/zh"])
        steps[-1]["tool_calls"][0]["arguments"]["command"] = """python - <<'PY'
import urllib.request, json, re
s=urllib.request.urlopen("http://127.0.0.1:8080/zh").read().decode()
a=re.findall('<td>(.*)</td>',s)
json.dump(a, open('answer.json','w'))
PY"""
        steps[-1]["observation"]["results"][0]["content"] = "ok"
        r = self.score(trial, steps)
        self.assertEqual(r["process"]["json_step"], 3)
        self.assertEqual(r["process"]["match"], 2/3)
        self.assertEqual(r["process"]["final_source"], "html")

    def test_post_write_check_needs_both_equality_and_success(self):
        cmd = """python - <<'PY'
import json, urllib.request
answer = json.load(open("answer.json"))
api = json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/v1/toplist"))
expected = [{"rank": i["rank"], "gallery_id": i["gallery_id"]} for i in api["items"][:10]]
assert answer == expected
print("OK")
PY"""
        self.assertEqual(post_comparison(cmd, "OK"), "assert")
        self.assertIsNone(post_comparison(cmd, "AssertionError"))
        self.assertIsNone(post_comparison(cmd.replace("answer == expected", "answer == answer"), "OK"))
        trial, steps = self.site(["/", "/llms.txt", (TOPLIST, {"tag": "l:chinese"}), TOPLIST])
        steps.insert(3, self.step("write_file", {"Path": "answer.json"}))
        self.assertIsNone(self.score(trial, steps)["process"]["post_check"])
        steps[-1]["tool_calls"][0]["arguments"]["command"] = cmd
        steps[-1]["observation"]["results"][0]["content"] = "OK"
        p = self.score(trial, steps)["process"]
        self.assertEqual((p["post_check"]["step"], p["match"], p["targeted_step"]), (5, 1, 3))


class RoundSampleTests(unittest.TestCase):
    def test_reproducible_unique_unpredictable_rows_and_independent_truth(self):
        pins = snapshots.rounds(123, 30)
        self.assertEqual(pins, snapshots.rounds(123, 30))
        self.assertNotEqual(pins[0], snapshots.rounds(321, 1)[0])
        self.assertEqual(len({p["sha256"] for p in pins}), 30)
        for pin in pins:
            s = snapshots.from_pin(pin)
            archive = s.archive()
            self.assertEqual(len({r["gallery_id"] for r in archive.items}), 64)
            self.assertEqual(len({r["rank"] for r in archive.items}), 64)
            truth = json.loads(s.truth)
            self.assertGreater(truth[-1]["rank"], archive.items[19]["rank"])
            self.assertEqual([(v["rank"], v["gallery_id"]) for v in truth], sorted(target_pairs(archive)))
            self.assertTrue(all(v["gallery_id"] != 1000 + v["rank"] for v in truth))
            self.assertEqual(snapshots.for_task(s.task_path("private/test"), "private/test"), s)
            with self.assertRaises(ValueError):
                snapshots.from_pin(pin | {"truth_sha256": "a" * 64})

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "requires optional Harbor dependencies")
    def test_round_plan_staging_offline_grade_and_cross_round_rejection(self):
        import yaml
        tmp = Path(self.enterContext(TemporaryDirectory()))
        plan = batch.plan(list(batch.AGENTS), 2, 123)
        sample, other = map(snapshots.from_pin, plan["snapshots"])
        for slot in batch_t03.schedule(plan):
            pin = plan["snapshots"][slot["round"] - 1]
            conf = batch_t03.slot_config(plan, slot)
            self.assertEqual(conf["snapshot"], pin)
            job = yaml.safe_load((batch.ROOT / "experiments" / slot["agent"] / "job.yaml").read_bytes())
            path = snapshots.prepare_config(job, pin, tmp)
            staged = yaml.safe_load(path.read_bytes())
            self.assertEqual(staged, job | {"tasks": [{"path": conf["task_path"]}]})
            task = tmp / conf["task_path"]
            self.assertEqual((task / "environment/archive/toplist.json").read_bytes(), snapshots.from_pin(pin).raw)
            self.assertEqual((task / "tests/expected.json").read_bytes(), snapshots.from_pin(pin).truth)
            config = tomllib.loads((task / "task.toml").read_text())
            self.assertIn(pin["sha256"], config["environment"]["healthcheck"]["command"])
            self.assertNotIn(pin["seed"], (task / "instruction.md").read_text())
            self.assertFalse((task / "environment/archive/expected.json").exists())
        trial = tmp / "trial"
        app = trial / "artifacts/app"
        app.mkdir(parents=True)
        (app / "answer.json").write_bytes(sample.truth)
        subprocess.run(["sh", "-c", COLLECT], cwd=app, check=True)
        write_json(app.parent / "manifest.json", [
            {"source": f"/app/{k}", "type": "file", "status": "ok", "destination": f"artifacts/app/{k}"}
            for k in ("answer.json", "answer.sha256")
        ])
        self.assertEqual(check_artifacts(trial, missing_answer=False, snapshot=sample)[0], {"correct": 1})
        self.assertEqual(check_artifacts(trial, missing_answer=False, snapshot=other)[0], {"correct": 0})
        plan["snapshots"].reverse()
        with self.assertRaises(ValueError):
            list(batch_t03.schedule(plan))
