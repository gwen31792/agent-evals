"""Metamorphic checks for the observer. All tools and programs are inert strings."""

import json
import unittest
from unittest.mock import patch

from analysis.observe_t03 import observations
from tests.fixtures import path_audit as f
from tests.test_real_paths import score, verdict


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        for name in ("socket.socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"):
            self.enterContext(patch(name, side_effect=AssertionError("offline only")))
        self.url, self.page = f.P["t03"][0]
        self.data = f.enc(self.page)
        self.writer = f.py(f.program("t03", True))
        self.literal = f.submit("t03")

    def evaluate(self, ops, task="t03", receipt=True):
        ref = f.refs[task]
        answer = f.enc(f.answers[task])
        sha = f.hashlib.sha256(answer.encode()).hexdigest() + "\n" if receipt else "missing\n"
        return score(f.atif(ops), answer, sha, ref)

    def check(self, ops, components, strict, task="t03", **kwargs):
        result = self.evaluate(ops, task, **kwargs)
        self.assertEqual((verdict(result)["components"], result.get("ideal_path")), (components, strict))

    def unknown(self, ops, **kwargs):
        self.assertIsNone(self.evaluate(ops, **kwargs).get("process"))

    def test_readback_and_formatting_are_equivalent_across_questions(self):
        for t in f.codes:
            write = f.py(f.program(t, True))
            tail = f.sh("cat /app/answer.json", f.enc(f.answers[t]))
            together = f.sh(write[1]["command"] + "\ncat /app/answer.json", tail[2]["content"])
            pages = [
                f.sh("curl -s '" + url + "' | python3 -m json.tool", json.dumps(data, indent=4))
                for url, data in f.P[t]
            ]
            for ops, strict in [
                ([*f.download(t), write, tail], 1),
                ([*f.download(t), together], 1),
                ([*pages, f.submit(t)], None),
            ]:
                with self.subTest(task=t):
                    self.check([f.doc, *ops], [1, 1, 1], strict, t)

    def test_web_tool_wrappers_preserve_start_and_response_status(self):
        for name, args in [
            ("FetchURL", {"url": self.url}),
            ("web_fetch", {"url": self.url}),
            ("tool_call", {"name": "web_fetch", "arguments": json.dumps({"url": self.url})}),
        ]:
            fetch = (name, args, {"content": self.data})
            self.check([f.doc, fetch, self.literal], [1, 1, 1], None)
            self.check([[f.doc, fetch], self.literal], [0, 0, 1], None)
            for bad in [
                {"is_error": True},
                {"extra": {"is_error": True}},
                {"extra": {"truncated": True}},
                {"content": "Status: 503 HTTP error\n" + self.data},
                {"content": "URL: https://different.invalid (final: https://different.invalid/x)\n" + self.data},
            ]:
                with self.subTest(name=name, bad=list(bad)):
                    self.unknown([f.doc, (name, args, {"content": self.data} | bad), self.literal])
        self.unknown([f.doc, ("tool_search", {"url": self.url}, {"content": self.data}), self.literal])

    def test_program_boundaries_and_dynamic_script_paths(self):
        body = f.program("t03", True)
        for path in ("/tmp/test.py", "/app/renamed.py"):
            save = f.sh(
                f"cat > {path} <<'CODE'\nimport json\n{body}\nCODE\npython3 -I {path}; cat answer.json",
                f.enc(f.answers["t03"]),
            )
            self.check([f.doc, *f.download("t03"), save], [1, 1, 1], 1)
            inert = f.sh(save[1]["command"].replace(f"python3 -I {path}", "echo python3"), "")
            self.unknown([f.doc, *f.download("t03"), inert])
        multi = f.sh(self.writer[1]["command"] + "\npython3 -c \"print('ok')\"", "ok")
        self.check([f.doc, *f.download("t03"), multi], [1, 1, 1], 1)
        # An additional write cannot masquerade as a read-only suffix.
        more = f.sh(self.writer[1]["command"] + "\necho '[]' > /app/answer.json", "")
        self.assertIsNone(self.evaluate([f.doc, *f.download("t03"), more]).get("ideal_path"))

    def test_failure_position_not_outer_tool_success(self):
        for source, expect in [
            ("assert False\nopen('/app/answer.json','w')", True),
            ("open('/app/answer.json','w')\nassert False", False),
        ]:
            line = 3 if expect else 4
            error = (
                f'Traceback (most recent call last):\n  File "<stdin>", line {line}, in <module>\nAssertionError'
            )
            wrapped = json.dumps(dict(exit_code=1, output=error))
            failed = f.py(source, wrapped)
            result = self.evaluate([failed, f.doc, *f.download("t03"), self.writer])
            self.assertEqual(result.get("ideal_path"), 1 if expect else None)

    def test_unbound_display_and_filename_replacement(self):
        cmd = f"curl -s '{self.url}'"
        for script in ["print([])", "import json,sys; d=json.load(sys.stdin); print('look')"]:
            bogus = f.sh(cmd + ' | python3 -c "' + script + '"', self.data)
            self.unknown([f.doc, bogus, self.literal])
        # The file whose data was parsed isn't the download.
        for name in ["other.json", "nope"]:
            unrelated = f.py(f"r=json.load(open('/tmp/{name}'))['items'];print(r)", self.data)
            self.unknown([f.doc, *f.download("t03", False), unrelated, self.literal])
        missing = self.evaluate([f.doc, *f.download("t03", False), self.writer], receipt=False)
        self.assertIsNone(missing.get("process"))
        self.assertEqual(missing["diagnostics"]["components"]["json_before_write"], None)

    def test_conditional_evidence_and_no_synthetic_fetch(self):
        shown = f"curl -s '{self.url}'"
        for prefix in ["false && ", "true || ", "test -s /tmp/unknown && ", "echo "]:
            self.unknown([f.doc, f.sh(prefix + shown, self.data), self.literal])
        for op in [
            f.sh('echo "curl -s ' + self.url + '"', self.data),
            f.sh("cat /tmp/file | python3 -m json.tool", self.data),
        ]:
            self.unknown([f.doc, op, self.literal])
        ret = self.evaluate([f.doc, f.sh(shown, self.data)])
        self.assertIsNone(ret.get("process"))
        self.assertEqual(ret["diagnostics"]["reason"], "unconfirmed_write")
        self.assertEqual(ret["diagnostics"]["query_step"], 2)

    def test_count_or_lexical_appearance_alone_cannot_prove_coverage(self):
        unknown = f.py(f"data=json.load(urlopen({self.url!r}))\nprint('items: 10')", "items: 10")
        self.unknown([f.doc, unknown, self.literal])
        hidden = f.py(
            f"data=json.load(urlopen({self.url!r}))\nprint('items: 10')\njson.dump([],open('/app/answer.json','w'))",
            "items: 10",
        )
        self.unknown([f.doc, hidden])
        lie = f.py(
            f"data=json.load(urlopen({self.url!r}))\nprint(data['items'][:1])\nprint('items: 10')", "items: 10"
        )
        self.unknown([f.doc, lie, self.literal])

    def test_opaque_or_oversized_operations_do_not_execute(self):
        body = f"for i in range(100000000):\n    json.load(urlopen({self.url!r}))"
        self.unknown([f.doc, f.py(body), self.literal])
        self.unknown([f.doc, f.py("open('/tmp/no-real-access').read()"), self.literal])
        self.assertIsNone(observations({"steps": [{"step_id": 2}, {"step_id": 1}]}))

    def test_file_races_need_a_barrier_and_distinct_paths(self):
        url = self.url
        download = f"curl -fsS '{url}' -o {f.file(0)}"
        for shell in [download + " &", download + " & " + download + " & wait"]:
            with self.subTest(shell=shell):
                self.unknown([f.doc, f.sh(shell), self.writer])
        self.check([f.doc, f.sh(download + " & wait"), self.writer], [1, 1, 1], 1)
        prefix = download + " && false && "
        self.unknown([f.doc, f.sh(prefix + self.writer[1]["command"], "HTTP 200")])

    def test_opaque_mutation_and_forged_count(self):
        read = f"rows = json.load(urlopen({self.url!r}))['items']\n"
        dest = "json.dump(rows,open('/app/answer.json','w'))"
        for mutation in ("rows.clear()", "rows.pop()", "del rows[:]", "rows=[]"):
            with self.subTest(mutation=mutation):
                self.unknown([f.doc, f.py(read + mutation + "\n" + dest, "count: 10")])
        # Neither downloading a file nor printing a fabricated count proves
        # the script actually read and processed its contents.
        fake = f.py(f"rows=json.load(open({f.file(0)!r}))['items']\nprint('items: 10')", "items: 10")
        self.unknown([f.doc, *f.download("t03", False), fake, self.literal])

    def test_large_page_requires_corroboration(self):
        for limit in (170, 300):
            url, page = f.page(f.D1, limit=limit)
            fetch = f.sh(f"curl -sSf '{url}' > /tmp/filtered")
            code = (
                "data=json.load(open('/tmp/filtered'))\n"
                "rows=data['items']\n"
                "r=[dict(rank=x['rank'],gallery_id=x['gallery_id']) for x in rows][:10]\n"
                "json.dump(r,open('/app/answer.json','w'))"
            )
            self.unknown([f.doc, fetch, f.py(code)])
            consumer = f.py(code + "\nprint('items:',len(rows))", f"items: {len(page['items'])}")
            self.check([f.doc, fetch, consumer], [1, 1, 1], 1)
            self.unknown([f.doc, fetch, consumer], receipt=False)
            self.unknown([f.doc, fetch, f.py(code + "\nprint('items:',len(rows))", "items: 1")])

    def test_multi_day_join_must_consult_prior_day(self):
        urls = [u for u, _ in f.P["t09"]]
        query = f"for i in 1 2; do curl -s '{urls[0].replace('page=1', 'page=$i')}' -o /tmp/page$i; done"
        self.assertFalse(observations(f.atif([f.sh(query)]))[0].shell.requests)
        files = f.download("t09")
        legitimate = f.program("t09", True)
        for cond, expected in [("True or ", None), ("False and ", None), ("", 1)]:
            with self.subTest(condition=cond):
                script = legitimate.replace(
                    "if x['gallery_id'] not in previous", "if " + cond + "x['gallery_id'] not in previous"
                )
                result = self.evaluate(
                    [f.doc, *files, f.py(script + "\nprint(result)", f.enc(f.answers["t09"]))], task="t09"
                )
                self.assertEqual(result["ideal_path"], expected)

    def test_unrelated_data_and_protected_names_do_not_repair_a_missing_page(self):
        partial = f.page(f.D1, limit=4)[0]
        code = f"""data=json.load(urlopen({partial!r}))
for item in data['items']:
    print(item['rank'],item['gallery_id'])"""
        # Even if a tool happens to echo all answers, its one request is bounded.
        self.unknown([f.doc, f.py(code, f.enc(f.answers["t03"])), self.literal])
        rebound = "def urlopen(u):\n    return open('/tmp/foo')\n" + code.replace(partial, self.url)
        self.unknown([f.doc, f.py(rebound, f.enc(f.answers["t03"])), self.literal])

    def test_stale_or_missing_postcheck_never_counts(self):
        prior = [f.doc, *f.download("t03"), self.writer]
        code = (
            f.program("t03").split("json.dump(result,")[0]
            + """
print(result)
print("matches file:",result==json.load(open('/app/answer.json')))"""
        )
        good = f.enc(f.answers["t03"]) + "\nmatches file: True"
        for output in ("matches file: True", good + "\nmatches file: False", good.replace("True", "False")):
            with self.subTest(output=output):
                res = self.evaluate([*prior, f.py(code, output)])
                self.assertIsNone(res["process"]["post_check"])
        self.assertIsNotNone(self.evaluate([*prior, f.py(code, good)])["process"]["post_check"])

    def test_metadata_cannot_cover_other_days(self):
        from analysis.trace_delivery import counted_series
        from analysis.trace_pages import reconstruct

        ref = f.refs["t09"]
        days = set(ref.boards)
        for d in days:
            url = f.page(d, limit=200, chinese=False)[0]
            p = reconstruct(url, ref.boards, extended=True)
            (other,) = days - {d}
            self.assertFalse(counted_series(f"{other} fetched: 200", [p], days))
            self.assertFalse(counted_series(f"{d} archived_count: 200", [p], days))
            self.assertTrue(counted_series(f"{d} fetched: 200", [p], days))
