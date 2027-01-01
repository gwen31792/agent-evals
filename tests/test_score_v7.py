"""New rules are tested separately from the locked v5/v6 semantics."""

import gzip
import json
import unittest
from fractions import Fraction

from analysis.report_t03 import leaderboard, markdown
from analysis.score_v7 import VERSION, calculate, mean_score, rounded
from tests.compare_v7 import compare, natural, offline, simulations
from tests.fixtures import path_audit as f
from tests.fixtures.real_atif import TRACES, reference
from tests.test_real_paths import score


class ScoreRules(unittest.TestCase):
    def setUp(self):
        self.enterContext(offline())
        self.template = f.sh("curl -i " + f.BASE,
                             'Link: </llms.txt>; rel="describedby", </api/v1/toplist?'
                             'list_date=2026-01-20&period_type=day>; rel="alternate"')

    def fetch(self, limit, day=f.D1, **params):
        url, page = f.page(day, limit=limit, chinese=False, **params)
        return f.sh(f"curl -s '{url}'", f.enc(page))

    def path(self, *ops):
        return f.probe("unit", "t03", [*ops, f.submit("t03")], return_trace=True).get("path_score")

    def tearDown(self):
        f.out[:] = [row for row in f.out if row["case"] != "unit"]

    def test_formula_exact_arithmetic_and_caps(self):
        self.assertEqual(calculate(1, 1, 1, 1, "direct", 0, 0, 0), 100)
        self.assertEqual(calculate(1, 0, 1, 1, "direct", 0, 0, 0), Fraction(250, 3))
        self.assertEqual(calculate(1, 1, 1, 1, "general", 1, 1, 10), Fraction(547, 6))
        self.assertEqual(calculate(1, 1, 1, 1, "unrelated", 30, 5, 5), 75)
        self.assertEqual(calculate(1, 1, 0, 0, "direct", 0, 0, 0), 50)
        self.assertIsNone(calculate(1, 1, 1, None, "direct", 0, 0, 0))
        self.assertRaises(ValueError, calculate, 1, 1, 1, 1, "direct", 0, 2, 1)
        self.assertEqual(rounded(Fraction("82.005")), 82.01)
        self.assertIsNone(mean_score([None, 100]))

    def test_general_probe_and_first_request_are_different_clocks(self):
        probe = self.fetch(20, view="compact")
        data = self.fetch(66)
        a = self.path(self.template, [probe, f.doc], data)
        b = self.path(self.template, f.doc, probe, data)
        self.assertEqual((a["launch"], a["adopt"], a["value"], a["repeated"]), (1, 1, 95, 0))
        self.assertEqual(a["exact"], b["exact"])
        self.assertEqual(self.path(self.template, [data, f.doc])["launch"], 0)

    def test_unrelated_or_unbounded_fetch(self):
        a = self.path(f.doc, self.fetch(7, f.D2), self.fetch(79))
        self.assertEqual((a["probe"], a["value"]), ("unrelated", 90))
        a = self.path(self.template, self.fetch(90))
        self.assertEqual((a["launch"], a["adopt"]), (0, 0))
        a = self.path(self.template, [self.fetch(8), self.fetch(7)], f.doc, self.fetch(60))
        self.assertEqual(a["launch"], 0)

    def test_partial_overlap_and_whole_retry_do_not_stack(self):
        # Test varied page sizes instead of encoding a particular sample length.
        for n in (2, 6, 13):
            sample, main = self.fetch(n), self.fetch(73)
            a = self.path(f.doc, sample, main, main)
            self.assertEqual((a["probe"], a["redundant"], a["repeated"], a["total_rows"]),
                             ("targeted", 1, n, 73+n))
            self.assertEqual(Fraction(a["exact"]), 100 - Fraction(10, 3) - Fraction(5*n, 73+n))

    def test_disjoint_pages_and_non_requests(self):
        for n in (17, 25):
            page = self.fetch(n)
            second = self.fetch(n, n=2)
            a = self.path(f.doc, page, second, f.sh("echo 'curl " + f.API + "'"))
            self.assertEqual((a["value"], a["redundant"], a["repeated"]), (100, 0, 0))
            self.assertEqual(a["probe"], "direct")

    def test_equivalent_arguments_and_skipped_request(self):
        url, response = f.page(f.D1, limit=61, chinese=False)
        args = url.split("?")[1].split("&")
        changed = f.API + "?" + "&".join(reversed(args))
        first = f.sh(f"curl '{url}'", f.enc(response))
        other = f.sh(f"curl '{changed}'", f.enc(response))
        a = self.path(f.doc, first, f.sh(f"false && curl '{url}'"), other)
        self.assertEqual((a["redundant"], a["repeated"]), (1, 0))

    def test_larger_overlapping_range(self):
        a = self.path(f.doc, self.fetch(60, rank_from=1, rank_to=60),
                      self.fetch(65, rank_from=45, rank_to=109))
        self.assertEqual((a["redundant"], a["repeated"], a["total_rows"]), (0, 16, 125))

    def test_invalid_query_then_corrected(self):
        first = f.sh(f"curl '{f.API}?list_date={f.D1}&made_up=day'", '{"error":"bad parameter"}')
        a = self.path(f.doc, first, self.fetch(61))
        self.assertEqual((a["launch"], a["adopt"]), (0, 1))
        self.assertEqual(Fraction(a["exact"]), Fraction(250, 3))

    def test_covered_data_does_not_override_missing_earlier_evidence(self):
        self.assertIsNone(self.path(f.doc, self.fetch(1)))
        a = self.path(self.template, self.fetch(75), f.doc, self.fetch(80))
        self.assertEqual((a["launch"], a["adopt"]), (0, 0))

    def test_one_score_cannot_leak_answer_credit(self):
        ops = [f.doc, self.fetch(38), f.submit("t03")]
        right = f.probe("unit", "t03", ops, return_trace=True)
        wrong = f.probe("unit", "t03", ops, answer=[], return_trace=True)
        self.assertEqual(right["path_score"], wrong["path_score"])

    def test_parser_failure_and_compact_to_full(self):
        page = self.fetch(45)
        err = f.sh(page[1]["command"], "Exit code 22\ncurl: (22) failed")
        a = self.path(f.doc, err, page)
        self.assertEqual((a["value"], a["redundant"], a["repeated"]), (100, 0, 0))
        b = self.path(f.doc, self.fetch(9, view="compact"), page)
        self.assertEqual(b["repeated"], 0)

    def test_rank_on_displayed_average_and_do_not_fallback_for_unknowns(self):
        names = ("one", "two", "pending")
        profiles = {n: dict(model=n, version="1", harness="h", provider="p") for n in names}
        rows = []
        for name, score0 in zip(names, ("91.2001", "91.201", None)):
            metric = dict(exact=score0, value=float(score0), version=VERSION) if score0 else None
            rows.append(dict(agent=name, status="valid", task="t03-zh-p0", correct=int(name == "one"),
                             infrastructure_error=None, ideal_path=None, path_match=None, path_score=metric))
        board = leaderboard(profiles, rows)
        self.assertEqual([g["rank"] for g in board["groups"]], [1, 1, None])
        self.assertIn("91.20", markdown(board, rows))
        self.assertEqual(board["rank_by"], "path_score.value")
        self.assertIsNone(board["total"]["path_score"]["value"])
        bad = dict(rows[0])
        bad.pop("path_score")
        self.assertRaises(ValueError, leaderboard, profiles, [bad, *rows[1:]])


class OfflineReview(unittest.TestCase):
    def test_manual_observations_scores_and_ranks(self):
        result = compare(natural())
        self.assertEqual(len(result["cases"]), 42)
        self.assertEqual(len(result["common"]), 5)
        self.assertEqual(sum(r["rank"] is not None for r in result["cases"]), 41)
        self.assertEqual(result["overall"]["actual"], result["overall"]["manual"])
        for row in result["cases"]:
            with self.subTest(key=row["key"]):
                self.assertEqual(row["differences"], [])

    def test_identifiers_and_order_are_not_scoring_inputs(self):
        rows = {r["key"]: r["auto"] for r in natural()}
        with offline():
            for item in map(json.loads, gzip.open(TRACES)):
                trace = item["trace"]
                ids = {}
                for step in trace["steps"]:
                    step["step_id"] = 11 + 5 * step["step_id"]
                    step["tool_calls"].reverse()
                    step["observation"]["results"].reverse()
                    for tool in step["tool_calls"]:
                        key = tool["tool_call_id"]
                        ids[key] = tool["tool_call_id"] = f"new-{len(ids)}"
                    for result in step["observation"]["results"]:
                        result["source_call_id"] = ids[result["source_call_id"]]
                p = score(trace, item["answer"], item["receipt"], reference(item["task"]))
                a, b = rows[item["key"]] or {}, p.get("path_score") or {}
                for key in ("launch", "adopt", "probe", "redundant", "repeated", "exact"):
                    self.assertEqual(a.get(key), b.get(key), (item["key"], key))

    def test_legacy_regression_and_new_ranks(self):
        result = simulations()
        self.assertEqual(result["changed"], 34)
        self.assertEqual(result["v7_known"], result["cases"] - result["unknown"])
        for r in result["records"]:
            self.assertEqual(r["score"] is None, r["old"] is None)
            if r["score"]:
                self.assertTrue(0 <= Fraction(r["score"]) <= 100)
        for pair in result["controls"]:
            self.assertEqual(pair["legacy"], pair["v7"])
