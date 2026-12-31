"""Replay the unchanged independent audit and verify every P1, P2 and control case."""

import unittest
from collections import Counter
from unittest.mock import patch

from tests.fixtures import path_audit as audit


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audit.out.clear()
        with (patch("socket.socket.connect", side_effect=AssertionError("offline only")),
              patch("subprocess.Popen", side_effect=AssertionError("never execute logged commands"))):
            cls.rows = audit.scenarios().copy()
        audit.out.clear()

    def test_six_task_suite(self):
        self.assertEqual(Counter(r["task"] for r in self.rows),
                         {"t03": 46, "t04": 28, "t05": 28, "t08": 28, "t09": 42, "t10": 96})
        self.assertEqual(len({(r["task"], r["case"]) for r in self.rows}), 268)

    def test_all_path_verdicts(self):
        expected = {
            (1, 1): {
                "control.visible", "control.silent", "control.all_printed", "time.backup",
                "time.edit_twice", "time.check_then_rewrite", "files.nopeek", "files.wc",
                "files.wc_visible", "files.cat", "mixed.first_page_printed", "write.path_variable",
                "slices.full", "params.curl_visible", "time.echo_url", "time.draft", "timing.both_ordered",
                "rank.B", "rank.A.quiet", "rank.A.debug", "rank.A.all", "partial_print",
                "parallel.both_docs", "truncation.unrelated", "truncation.retried",
                "write.assert_after", "join.get_visible", "join.get_silent", "postcheck.full",
            },
            (1/3, 0): {
                "control.early_curl", "time.env_early", "binding.docs_echoed", "timing.docs_delayed",
                "timing.docs_delayed_wget", "flip.A.normal", "flip.A.env",
            },
            (2/3, 0): {"flip.B.head_only"},
            (1, None): {"files.overwrite", "time.final_variable", "parallel.literal_first",
                        "parallel.script_first", "join.short_circuit", "join.no_check"},
            (None, None): {
                "control.missing", "time.variable_write", "time.direct_write", "postcheck.after_literal",
                "binding.cache_only", "slices.first", "slices.list_one", "params.url_page2", "params.curl_page2",
                "error.http404", "error.http404_statusline", "overwrite.data.json", "overwrite../data.json",
                "overwrite./app/data.json", "binding.headers_only", "time.failed_draft",
            },
        }
        verdicts = {name: outcome for outcome, names in expected.items() for name in names}
        checked = 0
        for r in self.rows:
            name = r["case"]
            with self.subTest(task=r["task"], case=name):
                key = "partial_print" if name.startswith("partial_print.") else name
                self.assertEqual((r["match"], r["strict"]), verdicts[key])
                if name in ("control.early_curl", "time.env_early", "flip.A.env", "flip.A.normal"):
                    self.assertEqual((r["query"], r["docs"]), (1, 2))
                if name == "time.backup":
                    self.assertEqual(r["write"], len(audit.P[r["task"]])+2)
                if name == "postcheck.full":
                    self.assertEqual(r["postcheck"], {"step": r["write"] + 1, "method": "assert"})
                else:
                    self.assertIsNone(r["postcheck"])
                checked += 1
        self.assertEqual(checked, 268)

    def test_equivalent_traces_and_concurrent_writes(self):
        rows = {(r["task"], r["case"]): r for r in self.rows}
        def evidence(code, name):
            return {k: v for k, v in rows[code, name].items() if k != "case"}
        for code in audit.codes:
            a = evidence(code, "parallel.literal_first")
            self.assertEqual(a, evidence(code, "parallel.script_first"))
            self.assertEqual(a["source"], "ambiguous_write")
            self.assertEqual(evidence(code, "control.silent"), evidence(code, "write.assert_after"))
            self.assertEqual(rows[code, "truncation.retried"]["query"], 2)
        for code in ("t09", "t10"):
            self.assertEqual(evidence(code, "join.get_silent"), evidence(code, "files.nopeek"))
            self.assertEqual(evidence(code, "join.get_visible"), evidence(code, "control.visible"))
        self.assertEqual(evidence("t09", "join.short_circuit"), evidence("t09", "join.no_check"))

    def test_partial_print_all_nonempty_proper_subsets(self):
        for code, sizes in (("t09", [100, 100, 20]), ("t10", [100, 8, 100, 13, 100, 12])):
            cases = {int(r["case"].split(".")[1]): r for r in self.rows
                     if r["case"].startswith("partial_print.") and r["task"] == code}
            self.assertEqual(set(cases), set(range(1, 2**len(sizes)-1)))
            for mask, r in cases.items():
                observed = sum(n for i, n in enumerate(sizes) if mask & (1 << i))
                self.assertEqual((r["observed"], r["inferred"]), (observed, sum(sizes)-observed))

    def test_stable_ranks_at_equal_accuracy(self):
        cases = {r["case"]: r for r in self.rows if "ranks" in r}
        self.assertEqual(len(cases), 5)
        for case, r in cases.items():
            self.assertEqual(r["accuracy"], {"A": 1, "B": 1})
            self.assertEqual(r["ranks"], {"A": 2 if case.startswith("flip.") else 1, "B": 1})


class BoundaryTests(unittest.TestCase):
    """Variants outside the audit suite, including mixtures of evidence types."""

    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("never execute logged commands")))
        self.url, self.page = audit.P["t03"][0]
        self.files = audit.download("t03", False)
        self.write = audit.py(audit.program("t03", True))

    def replay(self, *ops, code="t03"):
        audit.out.clear()
        try:
            return audit.probe("boundary", code, list(ops))
        finally:
            audit.out.clear()

    def test_actual_request_operands_and_static_text(self):
        for prefix in ("env LANG=C ", "LC_ALL=C ", "timeout 5 ", "command ", "/usr/bin/"):
            with self.subTest(prefix=prefix):
                early = audit.sh(f"{prefix}curl -s '{self.url}'", audit.enc(self.page))
                path = self.replay(early, audit.doc, *self.files, self.write)
                self.assertEqual((path["match"], path["query"]), (1/3, 1))
        for text in (audit.sh("echo 'curl " + self.url + "'", self.url),
                     audit.py(f"u={self.url!r}\nprint(u)", self.url)):
            self.assertEqual(self.replay(text, audit.doc, *self.files, self.write)["match"], 1)
        doc = audit.py(f"print(urlopen('{audit.BASE}/llms.txt').read().decode())", audit.doc[2]["content"])
        self.assertEqual(self.replay(doc, *self.files, self.write)["match"], 1)

    def test_literal_slice_range_and_opaque_rows(self):
        p = audit.P["t09"]
        program = audit.program("t09").split("previous=")[1]
        for expr, score in (("range(2)[:1]", None), ("(0,1)[:-1]", None),
                            ("[0,1][::-1]", 1), ("range(2)[0:2]", 1), ("[0,1][::0]", None)):
            body = f"""urls={[u for u, _ in p[:2]]!r}
L0=[]
for i in {expr}:
    L0.extend(json.load(urlopen(urls[i]))['items'])
L2=json.load(urlopen({p[2][0]!r}))['items']
previous=""" + program.replace("L0+L1", "L0")
            with self.subTest(expr=expr):
                self.assertEqual(self.replay(audit.doc, audit.py(body), code="t09")["match"], score)
        cut = audit.program("t09").replace("in L0+L1", "in (L0+L1)[:100]")
        self.assertIsNone(self.replay(audit.doc, audit.py(cut), code="t09")["match"])
        first_hundred = audit.program("t03").replace("limit=10&", "limit=100&")
        self.assertEqual(self.replay(audit.doc, audit.py(first_hundred))["strict"], 1)
        self.assertIsNone(self.replay(audit.doc, audit.py(first_hundred.replace("[:10]", "[:9]")))["match"])

    def test_transfer_parameters_and_explicit_failures(self):
        args = f"'{audit.API}' -d list_date={audit.D1} -d period_type=day --data-urlencode tag=l:chinese -d limit=10"
        for option, output, score in [
            ("--data-urlencode page=1", "", 1), ("--data-urlencode page=2", "", None),
            ("-d page=1 -d page=2", "", None), ("-d page=$n", "", None),
            ("--write-out '%{response_code}'", "503", None),
            ("--write-out '%{http_code}'", "200", 1),
            ("--write-out '%{http_code}'", "000", None),
        ]:
            req = audit.sh(f"curl --get -fsS {args} {option} --output {audit.file(0)}", output)
            with self.subTest(option=option, output=output):
                self.assertEqual(self.replay(audit.doc, req, self.write)["match"], score)

    def test_conflicting_print_is_not_repaired_from_receipt(self):
        cmd = audit.program("t10", preview=(0, 1))
        first, second = [page for _, page in audit.P["t10"][:2]]
        for changed in (second | {"archived_count": 999}, second | {"items": []},
                        second | {"items": [{"rank": 1, "gallery_id": -1}]}):
            visible = audit.py(cmd, audit.enc(first)+"\n"+audit.enc(changed))
            self.assertIsNone(self.replay(audit.doc, visible, code="t10")["match"])

    def test_file_alias_and_post_write_replacement(self):
        initial = audit.sh(f"curl -fsS '{self.url}' -o ./data.json")
        write = audit.py(audit.program("t03", True).replace(audit.file(0), "/app/data.json"))
        for read in ("stat data.json", "wc -c /app/data.json", "cp ./data.json /tmp/saved"):
            self.assertEqual(self.replay(audit.doc, initial, audit.sh(read), write)["strict"], 1)
        for change in ("cp /tmp/other ./data.json", "mv /tmp/other /app/data.json",
                       "echo '[]' > /app/./data.json", "cd /app; echo '[]' > data.json"):
            self.assertIsNone(self.replay(audit.doc, initial, audit.sh(change), write)["match"])
        # A replacement after the draft cannot link a later write to the old producer.
        old = audit.download("t03")
        path = self.replay(audit.doc, *old, self.write, audit.put(audit.file(0), "{}"), self.write)
        self.assertEqual((path["match"], path["strict"]), (1, None))

    def test_first_and_final_writes_have_different_roles(self):
        for draft in ("cp /tmp/draft ./answer.json", "mv /tmp/draft /app/answer.json"):
            self.assertIsNone(self.replay(audit.sh(draft), audit.doc, *self.files, self.write)["match"])
        for variable in ("out='./answer.json'", "from pathlib import Path\nout=Path('/app')/'answer.json'"):
            code = variable + "\n" + audit.program("t03").replace("open('/app/answer.json'", "open(out")
            self.assertEqual(self.replay(audit.doc, audit.py(code))["strict"], 1)
        printed = audit.memory("t03", [0])
        path = self.replay(audit.doc, printed, audit.submit("t03"))
        self.assertEqual((path["match"], path["strict"]), (1, None))

    def test_truncation_is_local_but_query_time_and_overwrites_survive(self):
        original = audit.download("t03")[0]
        cut = audit.sh(original[1]["command"], audit.enc(self.page), truncated=True)
        # Even syntactically complete output is unusable when the tool flagged truncation.
        self.assertIsNone(self.replay(audit.doc, cut, self.write)["match"])
        path = self.replay(cut, audit.doc, original, self.write)
        self.assertEqual((path["query"], path["match"], path["strict"]), (1, 1/3, 0))
        path = self.replay(audit.doc, original, cut, self.write)
        self.assertEqual((path["match"], path["strict"]), (1, None))
        truncated_doc = audit.sh(audit.doc[1]["command"], audit.doc[2]["content"], truncated=True)
        path = self.replay(truncated_doc, original, self.write)
        self.assertEqual((path["docs"], path["match"]), (None, 1/3))

    def test_overlapping_writes_and_a_later_definitive_write(self):
        ops = [audit.doc, *audit.download("t03"), audit.submit("t03"), self.write]
        original = audit.atif

        def delayed(operations):
            trace = original(operations)
            steps = trace["steps"]
            steps[3]["observation"]["results"].extend(steps[2]["observation"]["results"])
            steps[2]["observation"]["results"] = []
            return trace

        with patch.object(audit, "atif", side_effect=delayed):
            path = self.replay(*ops)
            self.assertEqual((path["source"], path["strict"]), ("ambiguous_write", None))
            self.assertEqual(self.replay(*ops, self.write)["strict"], 1)
        self.assertEqual(self.replay(*ops)["strict"], 1)

    def test_equivalent_id_checks_and_short_circuit_order(self):
        condition = "x['gallery_id'] not in previous"
        join = "x.get('gallery_id') not in previous"
        for new, expected in [
            (join, 1),
            (f"x.get('rank') <= 0 or {join}", 1),
            (f"x['rank'] >= 1 or {join}", None),
            (f"x['rank'] == 0 and {join}", None),
            (f"x['rank'] > 0 and {join}", 1),
            (f"x['rank'] > 1 or {join}", 1),  # rank 1 still reaches the right-hand side
            (f"(True if x['rank'] > 0 else {join})", None),
            (f"not (x['rank'] < 1) or {join}", None),
            (f"x.get('unknown') or {join}", None),
            ("x.get('rank') not in previous", None),
            ("123 not in previous", None),
        ]:
            with self.subTest(new=new):
                code = audit.program("t09", True).replace(condition, new)
                row = self.replay(audit.doc, *audit.download("t09"), audit.py(code), code="t09")
                self.assertEqual((row["match"], row["strict"]), (1, expected))

        wrong_key = audit.program("t09", True).replace("{x['gallery_id'] for", "{x['rank'] for")
        row = self.replay(audit.doc, *audit.download("t09"), audit.py(wrong_key), code="t09")
        self.assertIsNone(row["strict"])

    def test_assertions_do_not_manufacture_dependencies(self):
        body = audit.program("t03")
        for check in ("assert len(result) <= 10", "assert isinstance(result, list), 'bad type'"):
            self.assertEqual(self.replay(audit.doc, audit.py(body+"\n"+check))["strict"], 1)
        for check in ("assert False", "assert mutate(result)", "assert isinstance(result, list), mutate()"):
            self.assertIsNone(self.replay(audit.doc, audit.py(body+"\n"+check))["match"])
        failed = audit.py(body+"\nassert isinstance(result,list)", "AssertionError", extra={"exit_code": 1})
        self.assertIsNone(self.replay(audit.doc, failed)["match"])
        failed = audit.py(body+"\nassert len(result)==0", "AssertionError: expected no results")
        self.assertIsNone(self.replay(audit.doc, failed)["match"])
        shadowed = "def isinstance(x,t):\n    return True\n" + body + "\nassert isinstance(result,list)"
        self.assertIsNone(self.replay(audit.doc, audit.py(shadowed))["match"])
        artificial = audit.py("result=[]\n" + audit.dump + "\nassert isinstance(result,list)")
        self.assertIsNone(self.replay(audit.doc, artificial)["match"])

    def test_postcheck_requires_fresh_covered_and_compared_pages(self):
        for code in ("t03", "t09", "t10"):
            prior = [audit.doc, *audit.download(code), audit.py(audit.program(code, True))]
            preview = list(range(len(audit.P[code])))
            body = audit.program(code, preview=preview, after=True)
            output = audit.memory(code, preview, after=True)[2]["content"]
            comparison = "assert result==json.load(open('/app/answer.json'))"
            inactive = body.replace(comparison, "assert result == result")
            wrong_file = body.replace("/app/answer.json", "/tmp/unrelated.json")
            unconfirmed = output.removesuffix("OK")
            checks = [
                audit.memory(code, preview[:-1], after=True),
                audit.memory(code, [], after=True),
                audit.py(inactive, output),
                audit.py(wrong_file, output),
                audit.py(body, unconfirmed),
                audit.py(body, output, truncated=True),
                audit.py(body, output, is_error=True),
                audit.py(body.replace(comparison, "pass"), output),
            ]
            if code == "t09":
                checks.append(audit.py(body.replace(audit.formula[code], "chosen=L2[:8]"), output))
            for i, check in enumerate(checks):
                with self.subTest(code=code, i=i):
                    row = self.replay(*prior, check, code=code)
                    self.assertEqual((row["match"], row["strict"], row["postcheck"]), (1, 1, None))

            equal = body.replace(comparison + "\nprint('OK')",
                                 "print('match:', json.load(open('/app/answer.json')) == result)")
            row = self.replay(*prior, audit.py(equal, unconfirmed+"match: True"), code=code)
            self.assertEqual(row["postcheck"]["method"], "comparison")
            row = self.replay(*prior, audit.py(equal, unconfirmed+"match: False"), code=code)
            self.assertIsNone(row["postcheck"])

    def test_postcheck_can_span_calls_but_cannot_borrow_earlier_files(self):
        for code in ("t09", "t10"):
            prior = [audit.doc, *audit.download(code), audit.py(audit.program(code, True))]
            compare = audit.py(audit.program(code, local=True, after=True), "OK")
            fresh = audit.download(code)
            check = self.replay(*prior, *fresh, compare, code=code)
            self.assertEqual(check["postcheck"]["method"], "assert")
            for partial in ([], fresh[:-1], fresh[:-1]+[fresh[0]], audit.download(code, False)):
                self.assertIsNone(self.replay(*prior, *partial, compare, code=code)["postcheck"])
            no_prewrite = self.replay(audit.doc, audit.submit(code), *fresh, compare, code=code)
            self.assertIsNone(no_prewrite["match"])
