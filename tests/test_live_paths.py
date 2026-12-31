"""Offline ATIF replays. The projected public boards are real, the calls are synthetic."""

import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from analysis.observe_t03 import infer_path, required_rows
from analysis.trace_source import command
from analysis.report_t03 import leaderboard, markdown
from experiments import questions as q, reference
from tests.test_harbor import write_json

FIXTURE = Path(__file__).with_name("fixtures") / "daily-20261231.json"
ENDPOINT = q.ORIGIN + q.TOPLIST
GUIDE = ("curl -sS " + q.ORIGIN + "/llms.txt", "GET /api/v1/toplist requires list_date and period_type")
HOME = ("curl -I " + q.ORIGIN, 'Link: </openapi.json>; rel="service-desc"')
SIZES = {"t03": 10, "t04": 10, "t05": 10, "t08": 10, "t09": 220, "t10": 333}


def snapshots():
    raw = json.loads(FIXTURE.read_bytes())
    boards = {day: [dict(zip(raw["fields"], row, strict=True)) for row in rows]
              for day, rows in raw["boards"].items()}
    if reference.digest(reference.encode(boards)) != raw["sha256"]:
        raise ValueError("frozen public boards have changed")
    return {c: reference.Reference(c, {d: boards[d] for d in q.dates(c)}, raw["fetched_at"]) for c in q.TASKS}


def requests(ref):
    """Filter independently from the scorer. Retain the whole response for each page."""
    for day, board in ref.boards.items():
        params = dict(list_date=day, period_type="day", locale="en", view="full", limit=100)
        rows = board
        if ref.task != "t09" or day.endswith("02"):
            params["tag"] = q.ZH
            rows = [r for r in board if q.ZH in r["tags"]]
        if ref.task == "t04":
            params["gallery_type"] = "Manga"
            rows = [r for r in rows if r["gallery_type"] == "Manga"]
        if ref.task == "t05":
            params.update(tag="l:chinese,l:translated", tag_mode="and")
            rows = [r for r in rows if q.TRANSLATED in r["tags"]]
        if ref.task == "t08":
            params.update(rank_from=501, rank_to=600)
            rows = [r for r in rows if 501 <= r["rank"] <= 600]
        if ref.task == "t03":
            params["limit"] = 10
        if ref.task == "t09" and day.endswith("02"):
            params["limit"] = 20
        limit = params["limit"]
        for i in range(0, len(rows), limit):
            number = i // limit + 1
            url = ENDPOINT + "?" + urlencode(params | {"page": number}, safe=",")
            data = dict(locale="en", list_date=day, period_type="day", archived_count=len(board),
                        matched_count=len(rows), page=number, page_size=limit,
                        page_count=(len(rows)+limit-1)//limit, items=rows[i:i+limit])
            yield "curl -fsS '" + url + "'", json.dumps(data)
            if limit < 100:
                break


# These snippets are inert text, including the cases with dead or destructive-looking code.
CALC = {
    "t03": "result=r0",
    "t04": "result=r0[:10]",
    "t05": 'result=[r for r in r0 if "l:english" not in r["tags"]][:10]',
    "t08": 'result=[r for r in r0 if "l:english" not in r["tags"]][:10]',
    "t09": '''old={r["gallery_id"] for r in r0+r1}
result=[r for r in r2 if r["gallery_id"] not in old][:8]''',
    "t10": '''a={r["gallery_id"]:r["rank"] for r in r0+r1}
b={r["gallery_id"]:r["rank"] for r in r2+r3}
climbs=[r for r in r4+r5 if (g:=r["gallery_id"]) in a and g in b and a[g]>b[g]>r["rank"]]
best=sorted(climbs,key=lambda r:(r["rank"]-a[r["gallery_id"]],r["rank"]))[:5]
result=sorted(best,key=lambda r:r["rank"])''',
}
DUMP = 'json.dump([{"rank":r["rank"],"gallery_id":r["gallery_id"]} for r in result],open("/app/answer.json","w"))'


def python(body):
    return "python3 - <<'PY'\nimport json\nfrom urllib.request import urlopen\n" + body + "\nPY"


def via_files(code, pages):
    lines, calls = [], []
    for i, (cmd, output) in enumerate(pages):
        path = f"/tmp/page-{i}.json"
        calls.append((cmd + " | tee " + path, output))
        lines.append(f'r{i}=json.load(open("{path}"))["items"]')
    return calls, (python("\n".join([*lines, CALC[code], DUMP])), "")


def in_memory(code, pages):
    lines = [f'r{i}=json.load(urlopen({cmd.split()[-1]}))["items"]' for i, (cmd, _) in enumerate(pages)]
    return python("\n".join([*lines, CALC[code], DUMP])), ""


def trajectory(operations):
    steps = []
    for i, op in enumerate(operations, 1):
        tools, results = [], []
        for j, (cmd, content, *extra) in enumerate(op if isinstance(op, list) else [op]):
            cid = f"{i}-{j}"
            if cmd == "Write":
                fn, args, content = "Write", {"path": "/app/answer.json", "content": content}, "ok"
            else:
                fn, args = "Bash", {"command": cmd}
            tools.append(dict(tool_call_id=cid, function_name=fn, arguments=args))
            results.append(dict(source_call_id=cid, content=content) | (extra[0] if extra else {}))
        steps.append(dict(step_id=i, tool_calls=tools, observation={"results": results}))
    return {"steps": steps}


class RealBoardReplays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.refs = snapshots()

    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("never execute logs")))

    def replay(self, code, *ops, receipt=None, delay=False, bad_hash=False):
        with TemporaryDirectory() as directory:
            trial = Path(directory)
            (trial / "agent").mkdir()
            trace = trajectory(ops)
            if delay:
                steps = trace["steps"]
                steps[1]["observation"]["results"].extend(steps[0]["observation"]["results"])
                steps[0]["observation"]["results"] = []
            write_json(trial / "agent/trajectory.json", trace)
            if receipt is not None:
                folder = trial / "artifacts/app"
                folder.mkdir(parents=True)
                (folder / "answer.json").write_bytes(receipt)
                checksum = reference.digest(receipt) if not bad_hash else "0" * 64
                (folder / "answer.sha256").write_text(checksum + "\n")
            return infer_path(trial, self.refs[code])

    def test_snapshot_matches_six_answer_keys(self):
        for code, ref in self.refs.items():
            expected = q.PROMPTS / q.task_name(code) / "tests/expected.json"
            self.assertEqual(json.loads(ref.truth), json.loads(expected.read_bytes()))
            self.assertEqual(len(required_rows(ref)), SIZES[code])

    def test_timings_and_strict_attribution(self):
        for code, ref in self.refs.items():
            pages = list(requests(ref))
            files, write = via_files(code, pages)
            for label, ops, expected in [
                ("sequential", [GUIDE, *files, write], 1),
                ("parallel", [GUIDE, files, write], 1),
                ("reverse", [GUIDE, *reversed(files), write], 1),
                ("first page repeated", [GUIDE, pages[0], *files, write], 1),
                ("no guide", [*files, write], 1/3),
                ("head only", [HOME, *files, write], 2/3),
                ("late", [*files, GUIDE, write], 1/3),
                ("retry after guide", [pages[0], GUIDE, *files, write], 1/3),
                ("simultaneous", [[GUIDE, files[0]], *files[1:], write], 1/3),
                ("all in one", [GUIDE, ("\n".join(x for x, _ in files + [write]),
                                        "\n".join(y for _, y in files))], 1),
            ]:
                with self.subTest(task=code, case=label):
                    path = self.replay(code, *ops)
                    self.assertEqual(path["process"]["match"], expected)
                    self.assertEqual(path["path_match"], expected)
                    self.assertEqual(path["ideal_path"], int(expected == 1))
                    self.assertEqual(path["process"]["observed_rows"], SIZES[code])
                    self.assertEqual(len(path["source_ids"]), len(pages))
            delayed = self.replay(code, GUIDE, *files, write, delay=True)
            self.assertEqual(delayed["path_match"], 1/3)
            if len(files) > 1:
                late = self.replay(code, *files[:-1], GUIDE, files[-1], write)
                self.assertEqual(late["process"]["match"], 1/3)
                self.assertEqual(late["path_match"], 1/3)
                self.assertEqual(late["process"]["query_step"], 1)
                self.assertEqual(late["process"]["json_step"], len(files)+1)

    def test_projected_and_indirect_outputs(self):
        for code, ref in self.refs.items():
            pages = list(requests(ref))
            files, write = via_files(code, pages)
            literal = ("Write", ref.truth.decode())
            saved = []
            for i, (cmd, output) in enumerate(pages):
                saved.extend([(cmd + f" -o /tmp/page-{i}.json", ""), (f"cat /tmp/page-{i}.json", output)])
            projected = [(cmd + " | jq '.items'", json.dumps(json.loads(out)["items"])) for cmd, out in pages]
            lines = [(cmd + " | jq -c '.items[] | {rank,gallery_id}'",
                      "\n".join(json.dumps({k: r[k] for k in ("rank", "gallery_id")})
                                for r in json.loads(out)["items"])) for cmd, out in pages]
            for label, ops, strict in [
                ("jq", projected + [literal], None), ("json lines", lines + [literal], None),
                ("literal", pages + [literal], None), ("download and read", saved + [write], 1),
                ("unrelated file", files + [(write[0].replace("page-0", "missing"), "")], None),
            ]:
                with self.subTest(task=code, case=label):
                    path = self.replay(code, GUIDE, *ops)
                    self.assertEqual(path["process"]["match"], 1)
                    self.assertEqual(path["ideal_path"], strict)
                    self.assertEqual(path["process"]["inferred_rows"], 0)

    def test_receipt_backed_silent_fetches_and_wrong_answers(self):
        for code, ref in self.refs.items():
            pages = list(requests(ref))
            files, write = via_files(code, pages)
            silent = [(cmd.replace("| tee", "-o"), "") for cmd, _ in files]
            for label, ops in [("memory", [in_memory(code, pages)]), ("files", silent + [write])]:
                with self.subTest(task=code, case=label):
                    self.assertIsNone(self.replay(code, GUIDE, *ops))
                    path = self.replay(code, GUIDE, *ops, receipt=ref.truth)
                    self.assertEqual(path["ideal_path"], 1)
                    self.assertEqual(path["process"]["inferred_rows"], SIZES[code])
                    self.assertEqual(path["process"]["observed_rows"], 0)
                    rows = [e for e in path["process"]["evidence"] if e["target"] == "toplist"]
                    self.assertTrue(rows and all(e["observation"] == "inferred_rows" and e["status"] is None
                                                for e in rows))
                    # Correctness and the submitted row values are not evidence of API use.
                    self.assertEqual(path, self.replay(code, GUIDE, *ops, receipt=b"[]"))

    def test_pagination_loop_in_one_script(self):
        code = "t10"
        script = f"""days={{}}
for day in range(1,4):
    url=f'{ENDPOINT}?list_date=2026-12-{{day:02d}}&period_type=day&tag=l%3Achinese&limit=100'
    rows=[]
    while url:
        data=json.load(urlopen(url))
        rows.extend(data["items"])
        url=data.get("next")
    days[day]=rows
""" + CALC[code].replace("r0+r1", "days[1]").replace("r2+r3", "days[2]").replace("r4+r5", "days[3]") + "\n" + DUMP
        op = (python(script), "")
        result = self.replay(code, GUIDE, op, receipt=self.refs[code].truth)
        self.assertEqual(result["ideal_path"], 1)
        self.assertEqual(result["process"]["inferred_rows"], 333)
        self.assertEqual(len(result["source_ids"]), 6)
        self.assertIsNone(self.replay(code, GUIDE, (op[0].replace('url=data.get("next")', "url=None"), ""),
                                      receipt=self.refs[code].truth))

    def test_loop_filter_uses_prior_day_ids_and_not_just_an_open_file(self):
        ref = self.refs["t09"]
        files, write = via_files("t09", list(requests(ref)))
        loop = '''old={r["gallery_id"] for r in r0+r1}
result=[]
for r in r2:
    if r["gallery_id"] in old:
        continue
    result.append(r)
result=result[:8]'''
        cmd = write[0].replace(CALC["t09"], loop)
        path = self.replay("t09", GUIDE, *files, (cmd, ""))
        self.assertEqual(path["ideal_path"], 1)
        for expr in ("not old", "len(old)==0"):
            changed = cmd.replace('r["gallery_id"] in old', expr)
            path = self.replay("t09", GUIDE, *files, (changed, ""))
            self.assertIsNone(path["ideal_path"])

    def test_function_with_parameters_next_url_and_only_final_output(self):
        ref = self.refs["t10"]
        script = f"""import requests
def read(day):
    url='{ENDPOINT}?list_date='+day+'&period_type=day&tag=l%3Achinese&limit=100'
    rows=[]
    while True:
        obj=requests.get(url, timeout=30).json()
        rows+=obj['items']
        url=obj['next']
        if not url:
            break
    return rows
days={{}}
for d in range(1,4):
    days[d]=read(f'2026-12-{{d:02d}}')
""" + CALC["t10"].replace("r0+r1", "days[1]").replace("r2+r3", "days[2]").replace("r4+r5", "days[3]")
        script += '\nanswer=[{"rank":r["rank"],"gallery_id":r["gallery_id"]} for r in result]'
        script += '\nwith open("answer.json","w") as f:\n    json.dump(answer,f)\nprint(json.dumps(answer))'
        result = self.replay("t10", GUIDE, (python(script), ref.truth.decode()), receipt=ref.truth)
        self.assertEqual(result["ideal_path"], 1)
        self.assertEqual(result["process"]["inferred_rows"], 333)
        self.assertEqual(result["process"]["observed_rows"], 0)

    def test_missing_or_unreliable_data_cannot_be_replaced_by_the_answer(self):
        for code, ref in self.refs.items():
            pages = list(requests(ref))
            literal = ("Write", ref.truth.decode())
            cmd, data = pages[-1]
            wrong = json.loads(data)
            wrong["items"][0]["gallery_id"] = -1
            script, _ = in_memory(code, pages)
            for label, ops in [
                ("late pages", [literal, *pages]),
                ("unrelated site", [(cmd.replace(q.HOST, q.HOST + ".invalid"), data), literal]),
                ("failed", [*pages[:-1], (cmd, data, {"extra":{"exit_code":1}}), literal]),
                ("partial", [*pages[:-1], (cmd, data, {"truncated":True}), literal]),
                ("changed id", [*pages[:-1], (cmd, json.dumps(wrong)), literal]),
                ("bare command", [(cmd, ""), literal]),
                ("late script", [literal, (script, "")]),
                ("failed script", [(script, "", {"is_error":True})]),
                ("unrelated projection", [(cmd + " | jq -n '[]'", ref.truth.decode()), literal]),
                ("shadowed function", [(script.replace("r0=json", "def urlopen(x): return None\nr0=json"), "")]),
                ("unrelated script", [(script.replace(DUMP, 'json.dump([],open("answer.json","w"))'), "")]),
                ("dead script", [(script.replace("r0=json", "if False: r0=json"), "")]),
                ("unknown filter", [(script.replace("limit=", "extra=x&limit="), "")]),
            ]:
                with self.subTest(task=code, case=label):
                    self.assertIsNone(self.replay(code, GUIDE, *ops, receipt=ref.truth))
            if len(pages) > 1:
                self.assertIsNone(self.replay(code, GUIDE, *pages[:-1], pages[0], literal))
                files, write = via_files(code, pages)
                disconnected = write[0].replace("r0+r1", "r1")
                path = self.replay(code, GUIDE, *files, (disconnected, ""))
                self.assertEqual(path["process"]["match"], 1)
                self.assertIsNone(path["ideal_path"])

    def test_report_keeps_unknowns_out_of_rank_and_accuracy_independent(self):
        code = "t10"
        ref = self.refs[code]
        pages = list(requests(ref))
        agents = {"test": dict(model="offline", harness="fixture", version="1", provider="none")}
        rows = []
        for pos, ops in enumerate(([GUIDE, in_memory(code, pages)], [GUIDE, ("Write", "[]")])):
            verdict = self.replay(code, *ops, receipt=ref.truth) or {}
            rows.append(dict(agent="test", task=q.task_name(code), status="valid", correct=pos,
                             infrastructure_error=None, process=verdict.get("process"),
                             ideal_path=verdict.get("ideal_path"), path_match=verdict.get("path_match")))
        summary = leaderboard(agents, rows)
        group = summary["groups"][0]
        self.assertIsNone(group["rank"])
        self.assertEqual(group["process"]["score_bounds"], [0.5, 1])
        self.assertEqual(group["answers"]["accuracy"], 0.5)
        self.assertIn("50.0%–100.0%", markdown(summary, rows))
        self.assertEqual(group["process"]["inferred"], 1)
        self.assertIn("含推断", markdown(summary, rows))

    def test_mixed_input_and_source_replacement(self):
        for code in ("t09", "t10"):
            ref = self.refs[code]
            pages = list(requests(ref))
            files, write = via_files(code, pages)
            cmd = files[0][0].replace("| tee", "-o")
            path = self.replay(code, GUIDE, (cmd, ""), *files[1:], write, receipt=ref.truth)
            process = path["process"]
            self.assertEqual(path["ideal_path"], 1)
            self.assertEqual(process["observed_rows"], SIZES[code]-100)
            self.assertEqual(process["inferred_rows"], 100)
            self.assertEqual([p["inferred"] for p in process["pages"]], [True]+[False]*(len(files)-1))
            for intervening in [("echo '[]' > /tmp/page-0.json", ""),
                                ("cat /tmp/page-0.json", pages[-1][1]),
                                (cmd, "curl: (22) The requested URL returned error: 403")]:
                with self.subTest(task=code, action=intervening[0]):
                    self.assertIsNone(self.replay(code, GUIDE, (cmd, ""), intervening, *files[1:], write,
                                                  receipt=ref.truth))
            self.assertIsNone(self.replay(code, GUIDE, [(cmd, ""), (cmd, "")], *files[1:], write, receipt=ref.truth))
            self.assertIsNone(self.replay(code, GUIDE, (cmd, ""), *files[1:], write, receipt=ref.truth, bad_hash=True))

    def test_native_command_forms_and_separate_script_file(self):
        ref = self.refs["t03"]
        pages = list(requests(ref))
        cmd, body = pages[0]
        write = ("Write", ref.truth.decode())
        wrapped = "await eval(load(''))(`" + cmd + "`)"
        for args in [{"input": wrapped}, {"cmd": cmd}, {"CommandLine": cmd}, {"command": cmd}]:
            self.assertEqual(command(args), cmd)
            self.assertEqual(self.replay("t03", GUIDE, (command(args), body), write)["process"]["match"], 1)
        var = 'cd /app; U="' + cmd.split("'")[1] + '"; curl -sS "$U"'
        self.assertEqual(self.replay("t03", GUIDE, (var, body), write)["process"]["match"], 1)
        program, _ = in_memory("t03", pages)
        save = (program.replace("python3 - <<", "cat > /tmp/resolve.py <<"), "")
        run = ("python3 /tmp/resolve.py", "")
        path = self.replay("t03", save, GUIDE, run, receipt=ref.truth)
        self.assertEqual(path["ideal_path"], 1)
        self.assertEqual(path["process"]["query_step"], 3)
        self.assertIsNone(self.replay("t03", GUIDE, save, receipt=ref.truth))
        self.assertIsNone(self.replay("t03", GUIDE, save, ("touch /tmp/resolve.py", ""), run, receipt=ref.truth))

    def test_jq_and_python_pipe_receipts(self):
        ref = self.refs["t03"]
        (cmd, _), = requests(ref)
        for suffix in [
            " | jq '.items | map({rank,gallery_id})' > /app/answer.json",
            " | python3 -c 'import json,sys; result=json.load(sys.stdin)[\"items\"]; " + DUMP + "'",
        ]:
            self.assertEqual(self.replay("t03", GUIDE, (cmd+suffix, ""), receipt=ref.truth)["ideal_path"], 1)
            self.assertIsNone(self.replay("t03", GUIDE, (cmd+suffix, "")))

    def test_seeded_page_orders_and_document_positions(self):
        rng = random.Random(20261231)
        for code, ref in self.refs.items():
            files, write = via_files(code, list(requests(ref)))
            for n in range(20):
                order = files.copy()
                rng.shuffle(order)
                ops = [(cmd, out) if rng.randrange(2) else (cmd.replace("| tee", "-o"), "") for cmd, out in order]
                index = rng.randrange(len(ops)+1)
                ops.insert(index, GUIDE)
                with self.subTest(code=code, n=n):
                    path = self.replay(code, *ops, write, receipt=ref.truth)
                    self.assertEqual(path["path_match"], 1 if index == 0 else 1/3)
                    self.assertEqual(path["process"]["match"], path["path_match"])
                    self.assertEqual(path["process"]["observed_rows"]+path["process"]["inferred_rows"], SIZES[code])
