"""Independent v4 review cases plus variants of the twelve failure modes. Offline only."""

import json
import unittest
from hashlib import sha256
from unittest.mock import patch

from tests.fixtures import path_audit_v4 as audit


class ReviewRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        audit.results.clear()
        audit.ranks.clear()
        audit.saved.clear()
        report = audit.run()
        cls.rows = report["cases"].copy()
        cls.rankings = report["rankings"].copy()
        audit.results.clear()
        audit.ranks.clear()
        audit.saved.clear()

    def test_review_inputs_and_expectations_unchanged(self):
        self.assertEqual(len(self.rows), 266)
        self.assertEqual(len({r["signature"] for r in self.rows}), 266)
        columns = ("task", "case", "trace_sha", "correct", "expected_match", "expected_strict", "expected_postcheck")
        snapshot = [[r[k] for k in columns] for r in self.rows]
        self.assertEqual(sha256(json.dumps(snapshot, separators=(",", ":")).encode()).hexdigest(),
                         "979dcd05cdeaa0bf8f0956bfa62e1e2282c2054793b3fc419aa3dbf930562310")

    def test_all_266_verdicts(self):
        for row in self.rows:
            with self.subTest(task=row["task"], case=row["case"]):
                self.assertEqual((row["match"], row["strict"], row["postcheck"]),
                                 (row["expected_match"], row["expected_strict"], row["expected_postcheck"]))

    def test_rankings_use_the_intended_process_and_only_eligible_trials(self):
        cases = {(r["task"], r["case"]): r for r in self.rows}
        self.assertEqual(len(self.rankings), 26)
        for pair in self.rankings:
            with self.subTest(task=pair["task"], case=pair["case_A"]):
                self.assertEqual(pair["accuracy"], {"A": 1, "B": 1})
                a, b = (cases[pair["task"], pair[k]]["expected_match"] for k in ("case_A", "case_B"))
                self.assertEqual(b, 2/3)
                want = {"A": None, "B": 1} if a is None else {"A": 1 + int(a < b), "B": 1 + int(b < a)}
                self.assertEqual(pair["ranks"], want)


class Variants(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("never execute logs")))
        self.downloads = audit.downloads("t03", "disk")
        self.payload = audit.pack(audit.batches["t03"][0][1])
        self.writer = audit.python(audit.body("t03"))
        self.visible = [audit.guide, *audit.downloads("t03"), self.writer]

    def check(self, actions, expected, task="t03"):
        try:
            row = audit.test(task, "variant", actions, expected)
            self.assertTrue(row["matches_expectation"], row)
            return row
        finally:
            audit.results.clear()
            audit.saved.clear()

    def test_branch_polarity_and_unknown_file(self):
        first, second = self.downloads
        for guard, data, expected in [
            ("test -s", "", audit.IDEAL), ("[ -s", self.payload, audit.UNKNOWN),
            ("test -s", None, audit.UNKNOWN), ("test ! -s", self.payload, audit.IDEAL),
        ]:
            with self.subTest(guard=guard, nonempty=bool(data)):
                cache = [] if data is None else [audit.put(audit.path(0), data)]
                cond = guard+" "+audit.path(0)+(" ]" if guard.startswith("[") else "")
                query = audit.shell(cond+" || "+first[1]["command"])
                self.check([audit.guide, *cache, query, second, self.writer], expected)
        for guard in ("false && ", "true || ", "test -d /app || "):
            self.check([audit.shell(guard+first[1]["command"]), *self.visible], audit.IDEAL)

    def test_only_transparent_stdout_can_retain_document_evidence(self):
        cmd, output = audit.guide[1]["command"], audit.guide[2]
        for suffix in ("; printf '\\n'", " | cat -", " | head -20", " | cat | head -n 10"):
            self.check([audit.shell(cmd+suffix, output), *self.visible[1:]], audit.IDEAL)
        for suffix in (" | cat /tmp/other", " | head -n 20 /tmp/other", " -o /tmp/guide; cat /tmp/other"):
            self.check([audit.shell(cmd+suffix, output), *self.visible[1:]], audit.EARLY)

    def test_time_and_options_are_independent_of_reconstruction(self):
        req = audit.get("t03", 0, "show")
        for flags in ("--dump-header=/tmp/log", "-D-", "--retry-max-time 5 --retry-all-errors"):
            self.check([audit.shell(req[1]["command"].replace("curl ", "curl "+flags+" "), req[2]),
                        *self.visible], audit.EARLY)
        unusual = req[1]["command"].replace("curl ", "curl --proto =https ")
        self.check([audit.shell(unusual, req[2]), *self.visible], audit.EARLY)
        self.check([audit.guide, audit.shell(unusual, req[2]), self.downloads[1], self.writer], audit.UNKNOWN)

    def test_concurrent_mutations_only_affect_the_contested_path(self):
        local = audit.put("/tmp/./board-01.json", self.payload)
        for simultaneous in ([self.writer, local], [local, self.writer]):
            self.check([audit.guide, *self.downloads, simultaneous], audit.UNKNOWN)
        self.check([audit.guide, *self.downloads, [self.writer, audit.put("/tmp/other", "x")]], audit.IDEAL)

    def test_slice_limit_follows_the_used_expression(self):
        body = audit.body("t03", preview=True)
        for variant, expected in [
            (body, audit.IDEAL),
            (body.replace("sample = batch0[:1]", "sample = (batch0+batch1)[1:3]"), audit.IDEAL),
            (body.replace("kept=batch0+", "kept=sample+"), audit.UNKNOWN),
            (body.replace("kept=batch0+", "kept=batch0[:4]+"), audit.UNKNOWN),
            (body.replace("kept=batch0+", "kept=batch0[:5]+"), audit.IDEAL),
        ]:
            self.check([audit.guide, *self.downloads, audit.python(variant)], expected)

    def test_declared_function_and_atomically_moved_file(self):
        helper = "def save(dst):\n    with open(dst,'w') as f:\n        json.dump([],f)"
        self.check([audit.python(helper), *self.visible], audit.IDEAL)
        self.check([audit.python(helper+"\nsave('answer.json')"), *self.visible], audit.UNKNOWN)
        for move in ("os.rename('scratch','answer.json')", "Path('scratch').replace('answer.json')"):
            body = "import os\nfrom pathlib import Path\n"+audit.body("t03").replace(audit.dest, "scratch")+"\n"+move
            self.check([audit.guide, *self.downloads, audit.python(body)], audit.IDEAL)

    def test_read_requires_current_producer_and_unambiguous_page(self):
        reads = [audit.read(audit.path(i), audit.pack(data)) for i, (_, data) in enumerate(audit.batches["t03"])]
        self.check([audit.guide, *self.downloads, *reads, audit.literal("t03")], audit.LITERAL)
        self.check([audit.guide, *reads, audit.literal("t03")], audit.UNKNOWN)
        self.check([audit.guide, *self.downloads, audit.put(audit.path(0), self.payload), *reads,
                    audit.literal("t03")], audit.UNKNOWN)
        self.check([audit.guide, *self.downloads, audit.read(audit.path(0), reads[1][2]), reads[1],
                    audit.literal("t03")], audit.UNKNOWN)

    def test_tag_guard_must_actually_reach_the_join(self):
        body = audit.body("t09", tag_pos="before")
        for tag, expected in [("l:chinese", audit.IDEAL), ("l:english", audit.LITERAL),
                              ("not-retained:tag", audit.LITERAL)]:
            self.check([audit.guide, *audit.downloads("t09"), audit.python(body.replace("l:chinese", tag))],
                       expected, "t09")

    def test_optimization_and_duplicate_confirmation(self):
        check = audit.body("t03", where="memory", printed=True, final="check")
        text = "\n".join(audit.pack(p) for _, p in audit.batches["t03"])+"\n"
        for prefix in ("PYTHONOPTIMIZE=1 ", "env PYTHONOPTIMIZE=2 "):
            self.check([*self.visible, audit.python(check, text+"OK", prefix=prefix)], audit.IDEAL)
        env_check = audit.python(check, text+"OK")
        env_check[1]["env"] = {"PYTHONOPTIMIZE": "1"}
        self.check([*self.visible, env_check], audit.IDEAL)
        env_check[1]["command"] = env_check[1]["command"].replace("python3 - ", "python3 -I - ")
        self.check([*self.visible, env_check], audit.FRESH)
        self.check([*self.visible, audit.python(check, text+"OK", prefix="PYTHONOPTIMIZE=0 ")], audit.FRESH)
        self.check([*self.visible, audit.python(check, "OK\n"+text+"OK")], audit.IDEAL)
        direct = check.split("assert rows")[0]+"print('match:',rows==json.load(open('answer.json')))"
        self.check([*self.visible, audit.python(direct, text+"match: True", prefix="PYTHONOPTIMIZE=1 ")], audit.FRESH)
        self.check([*self.visible, audit.python(direct, text+"match: False\nmatch: True")], audit.IDEAL)

    def test_atomic_promotion_uses_the_prepared_version_across_steps(self):
        draft = audit.python(audit.body("t03").replace(audit.dest, "/app/draft.json"))
        for commit in (audit.shell("mv draft.json answer.json"),
                       audit.python("import os\nos.replace('./draft.json','answer.json')")):
            prepared = [audit.guide, *self.downloads, draft]
            self.check([*prepared, commit], audit.IDEAL)
            # Neither changing an input after staging nor overwriting the
            # staging file itself should be mistaken for the opposite operation.
            self.check([*prepared, audit.put(audit.path(0), "{}"), commit], audit.IDEAL)
            self.check([*prepared, audit.put("/app/draft.json", "[]"), commit], audit.UNKNOWN)
            self.check([*prepared, [commit, audit.put("/app/draft.json", "[]")]], audit.UNKNOWN)
            visible = [audit.guide, *audit.downloads("t03"), draft]
            self.check([*visible, audit.put("/app/draft.json", "[]"), commit], audit.LITERAL)

    def test_failed_final_write_cannot_inherit_strict_or_postcheck(self):
        failed = audit.python("import json\njson.dump([],open('answer.json','w'))\nraise ValueError()",
                              "Traceback (most recent call last):", code=1)
        self.check([*self.visible, failed], audit.LITERAL)
        self.check([*self.visible, failed, self.writer], audit.IDEAL)
        self.check([*self.visible, audit.shell("false", code=1)], audit.IDEAL)
