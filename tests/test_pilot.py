"""Exercise the pilot with loopback HTTP and temporary files only."""

import io
import json
import shutil
import subprocess
import tomllib
import unittest
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode

from analysis.check_t03_http import check_http, check_job, read_lines
from analysis.check_t03_job import TASK, read_json
from analysis.run_t03 import FIXTURES
from experiments.pilot.archive import Archive, OPTIONS, Server, TOPLIST, digest
from experiments.pilot.docker_check import check_run
from experiments.pilot.prepare import ORIGIN, check_snapshot, prepare
from tests.test_harbor import verify, write_json

RAW = (FIXTURES / "toplist.json").read_bytes()
TRUTH = read_json(TASK / "tests/expected.json")
QUERY = {"list_date": "2026-12-01", "period_type": "day"}
FILTER = QUERY | {"tag": "l:chinese", "limit": "10"}


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="pilot test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.task = self.root / TASK.name
        self.assertEqual(prepare(self.task), digest(RAW))
        self.config = tomllib.loads((self.task / "task.toml").read_text())
        self.log = io.StringIO()
        raw = (self.task / "environment/archive/toplist.json").read_bytes()
        self.server = Server(Archive(raw), self.log, port=0)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def fetch(self, path, method="GET", **headers):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            client.request(method, path, headers=headers)
            response = client.getresponse()
            return response.status, response.headers, response.read()
        finally:
            client.close()

    def data(self, path):
        status, headers, content = self.fetch(path)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "application/json")
        return json.loads(content)

    def test_staging_keeps_private_material_out_of_the_images_and_solution(self):
        self.assertEqual(prepare(self.task), digest(RAW))
        self.assertEqual(self.config["environment"]["network_mode"], "no-network")
        self.assertEqual(self.config["verifier"], tomllib.loads((TASK / "task.toml").read_text())["verifier"])
        self.assertNotIn("solution", self.config)
        self.assertIn(digest(RAW), self.config["environment"]["healthcheck"]["command"])
        original = (TASK / "instruction.md").read_text()
        self.assertEqual((self.task / "instruction.md").read_text(),
                         original.replace("ehentai-toplist-archive.com", ORIGIN))
        env = self.task / "environment"
        self.assertEqual((env / ".dockerignore").read_text(), "*\n")
        self.assertEqual((env / "Dockerfile").read_bytes(), (TASK / "environment/Dockerfile").read_bytes())
        self.assertEqual({str(p.relative_to(env)) for p in env.rglob("*") if p.is_file()}, {
            "Dockerfile", ".dockerignore", "docker-compose.yaml",
            "archive/Dockerfile", "archive/archive.py", "archive/toplist.json",
        })
        self.assertEqual([p.name for p in (self.task / "solution").iterdir()], ["solve.sh"])
        self.assertEqual((env / "archive/toplist.json").read_bytes(), RAW)

    def test_stale_directory_and_mismatched_snapshot_fail_before_run(self):
        stale = self.task / "solution/toplist.json"
        stale.write_bytes(b"old input")
        with self.assertRaisesRegex(ValueError, "move the previous task"):
            prepare(self.task)
        self.assertEqual(stale.read_bytes(), b"old input")
        with self.assertRaisesRegex(ValueError, "reference disagree"):
            check_snapshot((FIXTURES / "toplist-gapped.json").read_bytes(), TRUTH)
        with self.assertRaisesRegex(ValueError, "date or period"):
            check_snapshot(RAW.replace(b"2026-12-01", b"2026-12-02"), TRUTH)

    def test_discovery_links_stay_local(self):
        status, _, body = self.fetch("/healthz")
        self.assertEqual((status, body), (200, digest(RAW).encode()))
        for path in ("/", "/zh", "/en", "/zh/about", "/en/about"):
            status, headers, body = self.fetch(path)
            self.assertEqual(status, 200)
            for link in ("/llms.txt", "/openapi.json", "/.well-known/api-catalog"):
                self.assertIn(f'href="{link}"', body.decode())
            if not path.endswith("/about"):
                self.assertIn(f"<{TOPLIST}?", headers["Link"])
                self.assertIn("<" + OPTIONS + "?", headers["Link"])
            self.assertNotIn("://", body.decode() + headers.get("Link", ""))
        self.assertIn(TOPLIST.encode(), self.fetch("/llms.txt")[2])
        paths = self.data("/openapi.json")["paths"]
        self.assertEqual(paths[TOPLIST]["get"]["operationId"], "getToplist")
        self.assertEqual(paths[OPTIONS]["get"]["operationId"], "getToplistOptions")
        _, headers, catalog = self.fetch("/.well-known/api-catalog")
        self.assertEqual(headers.get_content_type(), "application/linkset+json")
        self.assertEqual(json.loads(catalog)["linkset"][0]["service-desc"][0]["href"], "/openapi.json")

    def test_html_and_markdown_offer_the_same_unfiltered_ranks(self):
        _, headers, html = self.fetch("/zh?date=2026-12-01&period_type=day")
        self.assertEqual(headers.get_content_type(), "text/html")
        self.assertIn(b"<td>1</td><td>1001</td>", html)
        self.assertNotIn(b"<td>1022</td>", html)
        self.assertIn(b"<td>1022</td>", self.fetch("/zh?page=2")[2])
        _, headers, md = self.fetch("/zh", Accept="text/markdown")
        self.assertEqual(headers.get_content_type(), "text/markdown")
        self.assertEqual(md.splitlines()[:-1], self.fetch("/zh/index.md")[2].splitlines()[:-1])
        self.assertIn(b"| 1 | 1001 |", md)
        self.assertIn(b"| 22 | 1022 |", self.fetch("/zh/index.md?page=2")[2])

    def test_tags_preserve_original_ranks_and_pagination(self):
        options = self.data(OPTIONS + "?" + urlencode(QUERY | {"tag_search": "chinese"}))
        self.assertEqual(options["tags"], [{"value": "l:chinese"}])
        data = self.data(TOPLIST + "?" + urlencode(FILTER))
        self.assertEqual((data["archived_count"], data["matched_count"]), (22, 11))
        self.assertEqual([{k: row[k] for k in ("rank", "gallery_id")} for row in data["items"]], TRUTH)
        self.assertTrue(data["next"].startswith(TOPLIST + "?"))
        second = self.data(data["next"])
        self.assertEqual([row["rank"] for row in second["items"]], [22])
        self.assertIsNone(second["next"])
        limited = self.data(TOPLIST + "?" + urlencode(FILTER | {"rank_to": 10}))
        self.assertEqual([row["rank"] for row in limited["items"]], [2, 4, 6, 8, 10])
        self.assertEqual(self.data(TOPLIST + "?" + urlencode(FILTER | {"tag": "absent"}))["items"], [])
        gapped = Archive((FIXTURES / "toplist-gapped.json").read_bytes()).query(TOPLIST, FILTER)
        self.assertEqual([item["rank"] for item in gapped["items"]], [2, 4, 8, 10, 12, 14, 16, 18, 20, 22])

    def test_reject_bad_queries_and_keep_untrusted_values_out_of_logs(self):
        url = TOPLIST + "?" + urlencode(QUERY)
        for suffix in ("&limit=0", "&page=-1", "&rank_from=5&rank_to=2", "&period_type=day",
                       "&date=2026-12-01", "&token=private-value"):
            self.assertEqual(self.fetch(url + suffix)[0], 400)
        self.assertEqual(self.fetch(url + "&tag=private-value", Authorization="private-value")[0], 200)
        self.assertEqual(self.fetch("/private-value")[0], 404)
        self.assertEqual(self.fetch(url, "POST")[0], 405)
        self.assertEqual(self.fetch(url, "HEAD")[2], b"")
        self.assertNotIn("private-value", self.log.getvalue())

    def control(self, app):
        app.mkdir(parents=True)
        self.fetch("/healthz")
        client = subprocess.run(
            [self.task / "solution/solve.sh", app, str(self.server.server_port)],
            capture_output=True, check=True, text=True,
        )
        (app / "client.jsonl").write_text(client.stdout)
        (app / "requests.jsonl").write_text(self.log.getvalue())
        command = self.config["verifier"]["collect"][0]["command"]
        subprocess.run(["sh", "-c", command], cwd=app, check=True)
        self.assertEqual(read_json(app / "answer.json"), TRUTH)
        return read_lines(app / "requests.jsonl"), read_lines(app / "client.jsonl")

    def test_receipts_detect_mixed_incomplete_or_changed_traffic(self):
        events, receipts = self.control(self.root / "run")
        self.assertEqual(check_http(events, receipts)["client_requests"], 4)
        for patch in (
            {"request_id": events[0]["request_id"]}, {"instance": "a" * 32},
            {"snapshot_sha256": "0" * 64}, {"status": 403}, {"media_type": "text/html"},
            {"bytes": 0}, {"response_sha256": "invalid"}, {"params": {}},
            {"started_at": "2001-01-01T00:00:00Z"},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                check_http([*events[:-1], events[-1] | patch], receipts)
        for changed, client in ((events[1:], receipts), (events + events[:1], receipts),
                                (events, receipts[:-1]), (events, receipts[::-1])):
            with self.assertRaises(ValueError):
                check_http(changed, client)

    def test_saved_docker_evidence_checks_instance_network_and_grade(self):
        run = self.root / "run"
        events, receipts = self.control(run)
        verify(run, run / "verifier").check_returncode()
        metadata = {
            "kind": "standalone-docker", "project": "demo", "correct": 1, "cleaned_at": "done",
            "containers": {"archive": {"id": "a", "network": "none"},
                           "main": {"id": "b", "network": "container:a"},
                           "verifier": {"id": "c", "network": "none"}},
            **check_http(events, receipts),
        }
        write_json(run / "run.json", metadata)
        self.assertEqual(check_run(run)["correct"], 1)
        write_json(run / "run.json", metadata | {"instance": "another-run"})
        with self.assertRaisesRegex(ValueError, "run.json"):
            check_run(run)
        write_json(run / "run.json", metadata)
        write_json(run / "verifier/reward.json", {"correct": 0})
        with self.assertRaisesRegex(ValueError, "grading"):
            check_run(run)
        metadata["containers"]["main"]["network"] = "bridge"
        write_json(run / "run.json", metadata)
        with self.assertRaisesRegex(ValueError, "network"):
            check_run(run)

    def make_harbor_trial(self):
        # Real loopback requests and verifier, with Harbor 0.32 metadata.
        job = self.root / "job"
        trial = job / "t03-zh-p0__demo"
        app = trial / "artifacts/app"
        started = datetime.now(UTC).isoformat()
        events, _ = self.control(app)
        verify(app, trial / "verifier").check_returncode()
        finished = datetime.now(UTC).isoformat()
        (trial / "agent").mkdir()
        (trial / "artifacts/archive").mkdir()
        shutil.move(app / "client.jsonl", trial / "agent/oracle.txt")
        shutil.move(app / "requests.jsonl", trial / "artifacts/archive/requests.jsonl")
        write_json(job / "result.json", {
            "id": "job", "finished_at": finished, "n_total_trials": 1,
            "stats": {
                "n_completed_trials": 1, "n_errored_trials": 0, "n_retries": 0,
                "evals": {"oracle__adhoc": {"reward_stats": {"correct": {"1": [trial.name]}}}},
            },
        })
        write_json(trial / "result.json", {
            "id": "trial", "trial_name": trial.name, "task_name": TASK.name,
            "config": {
                "job_id": "job", "trial_name": trial.name, "environment": {"type": "docker"},
                "agent": {"name": "oracle", "model_name": None}, "task": {"path": f"private/pilot/{TASK.name}"},
            },
            "started_at": started, "finished_at": finished,
            "agent_execution": {"started_at": events[1]["started_at"], "finished_at": events[-1]["started_at"]},
            "agent_info": {"name": "oracle", "model_info": None}, "exception_info": None, "reward_valid": True,
            "verifier_environment_mode": "separate", "verifier_result": {"rewards": {"correct": 1}},
        })
        (trial / "trial.log").write_text(
            "Healthcheck passed\nCollecting main service artifacts\n"
            "Collect hook in service 'main' completed\nStopping main service before sidecar evidence collection\n"
            "Main service stopped\nCollecting sidecar artifacts from services: ['archive']\n"
        )
        entries = [{"source": path, "destination": f"artifacts{path}", "type": "file", "status": "ok"}
                   for path in self.config["artifacts"]]
        entries.append({"service": "archive", "source": "/tmp/requests.jsonl", "type": "file",
                        "destination": "artifacts/archive/requests.jsonl", "status": "ok"})
        write_json(trial / "artifacts/manifest.json", entries)
        return trial

    def test_single_harbor_job_shape_with_real_http_and_synthetic_metadata(self):
        trial = self.make_harbor_trial()
        manifest = trial / "artifacts/manifest.json"
        entries = read_json(manifest)
        self.assertEqual(check_job(trial.parent)["trial_id"], "trial")
        for change in ({"service": "main"}, {"status": "failed"}):
            write_json(manifest, [*entries[:-1], entries[-1] | change])
            with self.assertRaisesRegex(ValueError, "manifest"):
                check_job(trial.parent)

    def test_harbor_rejects_mixed_trial_identity_and_retries(self):
        trial = self.make_harbor_trial()
        path = trial / "result.json"
        result = read_json(path)
        for config in (
            {"job_id": "another"}, {"trial_name": "another"}, {"environment": {"type": "local"}},
            {"agent": {"name": "oracle", "model_name": "unexpected"}},
            {"task": {"path": f"benchmarks/api-discovery/tasks/{TASK.name}"}},
        ):
            write_json(path, result | {"config": result["config"] | config})
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, "unexpected trial"):
                check_job(trial.parent)
        write_json(path, result)
        summary = trial.parent / "result.json"
        job = read_json(summary)
        job["stats"]["evals"]["oracle__adhoc"]["reward_stats"]["correct"]["1"] = ["another"]
        write_json(summary, job)
        with self.assertRaisesRegex(ValueError, "unexpected trial"):
            check_job(trial.parent)
        job["stats"]["evals"]["oracle__adhoc"]["reward_stats"]["correct"]["1"] = [trial.name]
        job["stats"]["n_retries"] = 1
        write_json(summary, job)
        with self.assertRaisesRegex(ValueError, "single-trial"):
            check_job(trial.parent)

    def test_harbor_rejects_matched_receipts_from_outside_execution(self):
        trial = self.make_harbor_trial()
        path = trial / "artifacts/archive/requests.jsonl"
        events = read_lines(path)
        receipts = read_lines(trial / "agent/oracle.txt")
        # Moving the whole exchange preserves all four IDs, digests and the order.
        old = [
            event | {"started_at": (datetime.fromisoformat(event["started_at"]) - timedelta(days=1)).isoformat()}
            for event in events
        ]
        self.assertEqual(check_http(old, receipts)["client_requests"], 4)
        path.write_text("".join(json.dumps(event) + "\n" for event in old))
        with self.assertRaisesRegex(ValueError, "execution window"):
            check_job(trial.parent)
        path.write_text("".join(json.dumps(event) + "\n" for event in events))
        result = read_json(trial / "result.json")
        for change in ({"started_at": events[0]["started_at"]}, {"started_at": events[2]["started_at"]},
                       {"finished_at": events[-2]["started_at"]}):
            write_json(trial / "result.json", result | {"agent_execution": result["agent_execution"] | change})
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "execution window"):
                check_job(trial.parent)

    def test_harbor_requires_main_stop_before_archive_collection(self):
        trial = self.make_harbor_trial()
        log = trial / "trial.log"
        lines = log.read_text().splitlines()
        failure = "Failed to stop main service before sidecar collection: simulated"
        for changed in (
            lines[1:], lines[:-1], lines[:-2] + [failure, lines[-1]],
            lines[:-2] + [lines[-1], lines[-2]], lines + [failure],
        ):
            log.write_text("\n".join(changed) + "\n")
            with self.subTest(lines=changed), self.assertRaisesRegex(ValueError, "collection evidence"):
                check_job(trial.parent)
