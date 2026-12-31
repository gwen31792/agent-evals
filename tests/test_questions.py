"""Contract and scoring tests. No network, model credentials, site replica or Docker."""

import importlib.util
import io
import json
import sqlite3
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from analysis import batch_t03
from analysis.observe_t03 import infer_path
from experiments import batch, native, questions, reference, run
from experiments.questions import EN, HOST, ORIGIN, TASKS, TOPLIST, TRANSLATED, ZH, dates, select
from tests.test_harbor import grading, write_json


def row(rank, gid, *tags, category=None):
    return {"rank": rank, "gallery_id": gid, "tags": list(tags), "gallery_type": category}


class SelectionTests(unittest.TestCase):
    def test_chinese_manga_and_tag_intersection(self):
        rows = [row(1, 100, EN, category="Manga"), row(3, 50, ZH), row(4, 9, EN, ZH, TRANSLATED, category="Manga"),
                row(11, 12, ZH, TRANSLATED), row(15, 91, "l:chinese text", TRANSLATED)]
        boards = {"2026-12-01": rows}
        self.assertEqual([r["rank"] for r in select("t03", boards)], [3, 4, 11])
        self.assertEqual(select("t04", boards), [{"rank": 4, "gallery_id": 9}])
        self.assertEqual(select("t05", boards), [{"rank": 11, "gallery_id": 12}])

    def test_gaps_and_inclusive_range(self):
        boards = {"2026-12-24": [row(500, 20, ZH), row(501, 23, ZH), row(539, 24, ZH, EN),
                                 row(600, 40, ZH), row(601, 77, ZH)]}
        self.assertEqual([r["rank"] for r in select("t08", boards)], [501, 600])

    def test_newcomers_must_be_missing_from_entire_previous_board(self):
        boards = {"2026-12-01": [row(97, 29, EN)],
                  "2026-12-02": [row(1, 29, ZH), row(7, 52, ZH), row(8, 19, EN)]}
        self.assertEqual(select("t09", boards), [{"rank": 7, "gallery_id": 52}])

    def test_continuous_climbs_and_cutoff_tie_are_sorted_by_last_day(self):
        records = [(100, 51, 10), (91, 60, 11), (72, 34, 2), (67, 27, 7), (53, 18, 3), (55, 19, 5),
                   (199, None, 1), (200, 200, 4), (201, 220, 6)]
        boards = {d: sorted([row(r[i], gid, ZH) for gid, r in enumerate(records, 1) if r[i] is not None],
                            key=lambda r: r["rank"]) for i, d in enumerate(dates("t10"))}
        self.assertEqual([r["rank"] for r in select("t10", boards)], [2, 3, 7, 10, 11])


class ReferenceTests(unittest.TestCase):
    def page(self, rows, **changes):
        return {"list_date": "2026-12-01", "period_type": "day", "archived_count": len(rows),
                "range_count": len(rows), "matched_count": len(rows), "rank_from": None, "rank_to": None,
                "page": 1, "page_size": reference.PAGE_SIZE, "page_count": 1, "next": None, "items": rows} | changes

    def test_unfiltered_pagination_and_private_fields(self):
        rows = [row(1, 91, EN) | {"gallery_name": "discard"}, row(7, 42, ZH)]
        url = ORIGIN + TOPLIST + "?list_date=2026-12-01&period_type=day&locale=en&view=full&limit=1&page=2"
        with patch.object(reference, "PAGE_SIZE", 1):
            one = self.page(rows, page_count=2, next=url, items=rows[:1])
            two = self.page(rows, page=2, page_count=2, items=rows[1:])
            with patch.object(reference, "fetch", side_effect=[one, two]) as get:
                result = reference.capture("t03")
            self.assertEqual(json.loads(result.truth), [{"rank": 7, "gallery_id": 42}])
            self.assertNotIn("discard", str(result.boards))
            self.assertEqual(len(get.call_args_list), 2)
            for i, call in enumerate(get.call_args_list, 1):
                query = parse_qs(urlsplit(call.args[0]).query)
                self.assertEqual(query["page"], [str(i)])
                self.assertEqual(query["view"], ["full"])
                self.assertNotIn("tag", query)
            for changed in (None, url.replace(HOST, "other.invalid"), url + "&tag=l:chinese",
                            url.replace("page=2", "page=3")):
                with patch.object(reference, "fetch", return_value=one | {"next": changed}) as get:
                    with self.assertRaises(ValueError):
                        reference.capture("t03")
                    get.assert_called_once()

    def test_empty_board_malformed_duplicate_and_misdated_data_are_not_answers(self):
        a = row(1, 22, ZH)
        for page in [self.page([]), self.page([a, a]), self.page([a], list_date="2026-12-02"),
                     self.page([a], period_type="month"), self.page([a], matched_count=3),
                     self.page([a | {"tags": None}]), self.page([a | {"rank": True}])]:
            with patch.object(reference, "fetch", return_value=page), self.assertRaises(ValueError):
                reference.capture("t03")
        with patch.object(reference, "fetch", return_value=self.page([row(1, 22, EN)])):
            self.assertEqual(reference.capture("t03").truth, b"[]")

    def test_d1_export_is_read_only_and_mismatches_stop_grading(self):
        db = Path(self.enterContext(TemporaryDirectory())) / "archive.db"
        connection = sqlite3.connect(db)
        connection.executescript("""
            CREATE TABLE toplist_items_2026 (rank, gallery_id, list_date, period_type);
            CREATE TABLE galleries (gallery_id, gallery_type, tags);
            INSERT INTO galleries VALUES (42, ' Manga ', 'l:chinese, p:example');
            INSERT INTO toplist_items_2026 VALUES (19,42,'2026-12-01','month'),(7,42,'2026-12-01','day');
        """)
        connection.close()
        raw = db.read_bytes()
        page = self.page([row(7, 42, ZH, category="Manga")])
        with patch.object(reference, "fetch", return_value=page):
            ref = reference.capture("t04", db)
            self.assertEqual(ref.source, reference.CROSS_CHECKED)
            self.assertEqual(json.loads(ref.truth), [{"rank": 7, "gallery_id": 42}])
            page["items"][0]["gallery_type"] = None
            with self.assertRaisesRegex(ValueError, "disagree"):
                reference.capture("t04", db)
        self.assertEqual(raw, db.read_bytes())

    def test_host_data_only_and_offline_replay(self):
        with TemporaryDirectory() as name, patch.object(reference, "fetch", side_effect=AssertionError):
            root = Path(name)
            for code in TASKS:
                ref = grading(code)
                job = root / code
                job.mkdir()
                ref.save(job)
                path = reference.task_path(ref.pin)
                self.assertEqual(reference.load(job, path), ref)
                with self.assertRaises(ValueError):
                    reference.load(job, "private/elsewhere/" + questions.task_name(code))
                native.prepare_task(root / path, "api.openai.com", code=code, grading=ref)
                self.assertEqual((root / path / "tests/expected.json").read_bytes(), ref.truth)
                self.assertEqual([p.name for p in (root / path / "environment").iterdir()], ["Dockerfile"])
                prompt = (root / path / "instruction.md").read_text()
                self.assertIn(ORIGIN, prompt)
                self.assertNotIn(TOPLIST, prompt)
                self.assertNotIn("127.0.0.1", prompt)
                self.assertNotIn(ref.pin["sha256"], prompt)


class EvidenceTests(unittest.TestCase):
    def evidence(self, code, operations):
        job = Path(self.enterContext(TemporaryDirectory()))
        self.job = job
        (job / "agent").mkdir()
        steps = []
        for i, (cmd, output) in enumerate(operations):
            steps.append({"tool_calls": [{"tool_call_id": str(i), "arguments": {"command": cmd}}],
                          "observation": {"results": [{"source_call_id": str(i), "content": output}]}})
        steps.append({"tool_calls": [{"tool_call_id": "write", "function_name": "Write",
                                      "arguments": {"path": "/app/answer.json", "content": "[]"}}],
                      "observation": {"results": [{"source_call_id": "write", "content": "ok"}]}})
        write_json(job / "agent/trajectory.json", {"steps": steps})
        return infer_path(job, grading(code))

    def test_only_delivered_production_evidence_counts(self):
        doc = ("curl " + ORIGIN + "/llms.txt", "GET /api/v1/toplist with list_date and period_type")
        get = "curl '" + ORIGIN + TOPLIST + "?list_date=2026-12-01&period_type=day&tag=l%3Achinese'"
        body = json.dumps({"list_date": "2026-12-01", "period_type": "day", "archived_count": 1,
                           "items": [{"rank": 10, "gallery_id": 42}]})
        result = self.evidence("t03", [doc, (get, body)])
        self.assertEqual(result["process"]["match"], 1)
        self.assertIsNone(result["ideal_path"])
        self.assertEqual(self.evidence("t03", [(get, body), doc])["process"]["match"], 1/3)
        for cmd, output in ((get, ""), (get.replace(HOST, HOST + ".invalid"), body),
                            (get, body.replace("42", "77")), (get, body.replace("12-01", "12-02"))):
            self.assertIsNone(self.evidence("t03", [doc, (cmd, output)]))

    def test_post_write_checks_cannot_supply_missing_pre_write_evidence(self):
        get = ORIGIN + TOPLIST + "?list_date=2026-12-01&period_type=day"
        body = json.dumps({"list_date": "2026-12-01", "period_type": "day", "archived_count": 1,
                           "items": [{"rank": 10, "gallery_id": 42}]})
        early = ("echo '[]' > /app/answer.json", "")
        self.assertIsNone(self.evidence("t03", [early, (f"curl '{get}'", body)]))

    def test_attribution_requires_a_file_dependency(self):
        get = ORIGIN + TOPLIST + "?list_date=2026-12-01&period_type=day"
        body = json.dumps({"list_date": "2026-12-01", "period_type": "day", "archived_count": 1,
                           "items": [{"rank": 10, "gallery_id": 42}]})
        self.evidence("t03", [(f"curl '{get}' | tee /tmp/day", body)])
        script = """python3 - <<'ENDPY'
import json
data = json.load(open('/tmp/day'))
json.dump(data['items'],open('answer.json','w'))
ENDPY"""
        trajectory = self.job / "agent/trajectory.json"
        data = json.loads(trajectory.read_bytes())
        data["steps"][-1]["tool_calls"][0].update(function_name="exec", arguments={"command": script})
        write_json(trajectory, data)
        self.assertEqual(infer_path(self.job, grading())["data_source"], "json_api")
        data["steps"][-1]["tool_calls"][0]["arguments"]["command"] = script.replace("/tmp/day", "/tmp/other")
        write_json(trajectory, data)
        self.assertIsNone(infer_path(self.job, grading())["ideal_path"])

    def test_duplicate_dates_do_not_satisfy_cross_day_coverage(self):
        requests = []
        for date, rows in grading("t10").boards.items():
            requests.append((f"curl '{ORIGIN}{TOPLIST}?list_date={date}&period_type=day'",
                             json.dumps({"list_date": date, "period_type": "day", "archived_count": 1, "items": rows})))
        self.assertIsNone(self.evidence("t10", [requests[0], requests[0], requests[2]]))
        process = self.evidence("t10", requests)["process"]
        self.assertEqual(process["query_step"], 1)
        self.assertEqual(process["json_step"], 3)


@unittest.skipUnless(importlib.util.find_spec("harbor"), "requires Harbor")
class PlanTests(unittest.TestCase):
    def test_offline_plans_for_every_pair(self):
        with (patch.object(reference, "fetch", side_effect=AssertionError),
              patch.object(native, "local_key", side_effect=AssertionError),
              patch.object(batch, "execute", side_effect=AssertionError)):
            for code in TASKS:
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(batch.main(["--task", code, "--rounds", "2"]), 0)
                plan = json.loads(output.getvalue())
                self.assertEqual(len(list(batch_t03.schedule(plan))), 14)
                self.assertEqual(plan["origin"], ORIGIN)
                self.assertNotIn("reference", plan)
                for agent in plan["agents"].values():
                    self.assertEqual(agent["allowed_hosts"][0], HOST)
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(run.main(["--task", code, "--dry-run"]), 0)

    def test_launch_builds_one_real_task_per_agent_without_starting_harbor(self):
        import subprocess
        from harbor.models.task.task import Task

        prepare = native.prepare_task
        with (TemporaryDirectory() as directory, patch("builtins.print"),
              patch.object(reference, "capture", side_effect=AssertionError),
              patch.object(native, "local_key", side_effect=AssertionError)):
            for code in TASKS:
                ref = grading(code)
                path = reference.task_path(ref.pin)
                for name, agent in run.AGENTS.items():
                    with (self.subTest(code=code, agent=name), patch.object(subprocess, "run") as start,
                          patch.object(native, "prepare_task") as stage):
                        # Redirect only the staging root. Keep the CLI and YAML lookup in this checkout.
                        stage.side_effect = lambda dest, host, **kw: prepare(
                            Path(directory) / dest.relative_to(native.ROOT), host, **kw)
                        start.return_value = SimpleNamespace(returncode=1)
                        with self.assertRaisesRegex(RuntimeError, "before .*injection"):
                            agent.run(live=True, task=code, grading=ref)
                        start.assert_called_once()
                        argv = start.call_args.args[0]
                        self.assertEqual(argv[argv.index("--path") + 1], path)
                        self.assertEqual(str(argv[argv.index("--config") + 1]), f"experiments/{name}/job.yaml")
                        self.assertTrue(argv[argv.index("--job-name") + 1].startswith(f"{code}-{name}-"))
                        task = Task(Path(directory) / path)
                        self.assertEqual(task.name, questions.task_name(code))
                        self.assertEqual(task.instruction, questions.instruction(code))
                        self.assertEqual((Path(directory) / path / "tests/expected.json").read_bytes(), ref.truth)

    def test_reference_change_prevents_final_report(self):
        with TemporaryDirectory() as name, redirect_stdout(io.StringIO()):
            dest = Path(name) / "batch"
            manifest = batch.plan(["glm"], 1, 1, measure=False)
            ref = grading()
            changed = grading()
            changed.boards["2026-12-01"][0]["rank"] = 7

            def run_one(agent, callback, meter, frozen):
                self.assertIs(frozen, ref)
                callback(Path("t03-glm-20261230T144019Z-12345678"))
                return 0

            row = {"agent": "glm", "status": "valid", "correct": 1, "ideal_path": None,
                   "infrastructure_error": None, "position": 1, "round": 1}
            with patch.object(batch, "audit_attempt", return_value=row):
                self.assertEqual(batch.execute(manifest, dest, run_one, grading=ref, recheck=lambda: changed), 1)
            self.assertEqual(manifest["status"], "reference_changed")
            self.assertFalse(dest.with_suffix(".md").exists())
