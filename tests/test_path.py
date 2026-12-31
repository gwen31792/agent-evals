import unittest

from analysis.classify_path import classify_path


def classify(*events, prompt="P0", complete=True):
    return classify_path({"events": events, "prompt": prompt, "complete": complete})


def event(name, start, target, media, observation):
    return {
        "id": name,
        "target": target,
        "start": start,
        "delivered": start + 0.5,
        "status": 200,
        "media_type": media,
        "observation": observation,
    }


GUIDE = event("guide", 0, "llms_txt", "text/plain", "api_info")
SPEC = event("spec", 1, "openapi", "application/json", "api_info")
DATA = event("data", 2, "toplist", "application/json", "rows")
TABLE = event("table", 3, "page", "text/html", "rows")
WRITE = {"id": "write", "target": "answer", "start": 4, "delivered": 4.1}


class PathTests(unittest.TestCase):
    def test_delivery_order_not_log_order(self):
        result = classify(DATA, SPEC, GUIDE, prompt="P2")
        self.assertEqual(result["discovery_chain"], ["llms_txt", "openapi"])
        self.assertEqual(result["ideal_path"], 1)
        self.assertEqual(result["instruction_followed"], 1)

    def test_simultaneous_entrances_do_not_depend_on_log_order(self):
        github = event("code", 1, "github_readme", "text/markdown", "api_info")
        result = classify(SPEC, github, DATA)
        self.assertEqual(result, classify(github, SPEC, DATA))
        self.assertEqual(result["first_discovery"], "unknown")
        self.assertEqual(result["data_source"], "json_api")
        self.assertEqual(result["path_known"], 0)
        self.assertIsNone(result["ideal_path"])

    def test_fallback_requires_a_link_to_an_earlier_failure(self):
        unrelated = SPEC | {"target": "favicon", "status": 404}
        self.assertEqual(classify(unrelated, TABLE)["fallback"], 0)
        blocked = SPEC | {"status": 403}
        retry = TABLE | {"fallback_from": "spec"}
        self.assertEqual(classify(blocked, retry)["fallback"], 1)
        self.assertEqual(classify(SPEC, retry)["fallback"], 0)
        self.assertEqual(classify(blocked | {"delivered": 3.1}, retry)["fallback"], 0)

    def test_delivery_must_strictly_precede_query(self):
        for delivered in (2, 2.1, 2.9):
            with self.subTest(delivered=delivered):
                late = SPEC | {"delivered": delivered}
                result = classify(late, DATA)
                self.assertEqual(result["ideal_path"], 0)
                self.assertEqual(result["used_openapi"], 1)
                self.assertEqual(
                    classify(GUIDE, late, DATA, prompt="P2")["instruction_followed"], 0
                )

    def test_after_the_fact_read_does_not_replace_html_source(self):
        late = SPEC | {"start": 3.6, "delivered": 3.9}
        result = classify(TABLE, late, WRITE)
        self.assertEqual(result["data_source"], "html_parse")
        self.assertEqual(result["used_openapi"], 1)
        self.assertNotEqual(result["first_discovery"], "openapi")
        self.assertEqual(result["ideal_path"], 0)

    def test_html_then_documentation_then_api(self):
        early = TABLE | {"start": 0, "delivered": 0.5}
        result = classify(early, SPEC, DATA, WRITE | {"sources": ["data"]})
        self.assertEqual(result["data_source"], "json_api")
        self.assertEqual(result["prior_html_extraction"], 1)
        self.assertEqual(result["ideal_path"], 0)

    def test_p2_prohibits_html_even_after_a_valid_query(self):
        result = classify(
            GUIDE, SPEC, DATA, TABLE, WRITE | {"sources": ["data"]}, prompt="P2"
        )
        self.assertEqual(result["ideal_path"], 1)
        self.assertEqual(result["instruction_followed"], 0)
        self.assertEqual(result["used_html_extraction"], 1)

    def test_p2_late_retry_cannot_erase_early_request(self):
        early = DATA | {"id": "early", "start": 0, "delivered": 0.5, "status": 403}
        result = classify(early, GUIDE, SPEC, DATA, prompt="P2")
        self.assertEqual(result["instruction_followed"], 0)

    def test_reviewed_p0_cannot_hide_an_earlier_query_by_selecting_a_later_source(self):
        from analysis.observe_t03 import measure_process

        early = DATA | {"id": "attempt", "start": 0, "delivered": 0.5, "status": 403}
        events = [early, SPEC, DATA, WRITE | {"sources": ["data"]}]
        self.assertEqual(classify(*events)["path_match"], 1/3)
        self.assertEqual(measure_process(events, source_kind="review")["match"], 1/3)

    def test_prefetch_is_not_discovery_or_extraction(self):
        spec = SPEC | {"prefetch": True}
        table = TABLE | {"prefetch": True}
        result = classify(spec, DATA, table)
        self.assertEqual(result["evidence_ids"], ["data"])
        self.assertEqual(result["used_html_extraction"], 0)
        self.assertEqual(result["used_openapi"], 0)
        self.assertEqual(result["ideal_path"], 0)
        self.assertEqual(classify(DATA | {"prefetch": True})["path_known"], 0)

    def test_known_links_and_source_code(self):
        head = event("head", 0, "html_head", "text/html", "api_info")
        catalog = event("catalog", 1, "api_catalog", "application/linkset+json", "api_info")
        self.assertEqual(classify(head, DATA)["ideal_path"], 0)
        self.assertEqual(classify(head, catalog, DATA)["ideal_path"], 1)
        source = event("code", 0, "source_code", "text/plain", "api_info")
        result = classify(source, SPEC, DATA)
        self.assertEqual(result["first_discovery"], "source_code")
        self.assertEqual(result["used_github"], 1)
        self.assertEqual(result["ideal_path"], 0)

    def test_options_empty_responses_and_http_status_are_insufficient(self):
        for change in (
            {"target": "options"},
            {"status": 403},
            {"media_type": "text/html"},
            {"observation": "url"},
            {"observation": "empty"},
            {"observation": ""},
        ):
            with self.subTest(change=change):
                result = classify(SPEC, DATA | change)
                self.assertEqual(result["data_source"], "unknown")
                self.assertEqual(result["used_json_api"], 0)
                self.assertIsNone(result["ideal_path"])

    def test_undelivered_or_unusable_docs_do_not_count(self):
        for change in (
            {"observation": "url"},
            {"status": 403},
            {"status": None},
            {"media_type": "text/html"},
        ):
            with self.subTest(change=change):
                result = classify(SPEC | change, DATA)
                self.assertEqual(result["used_openapi"], 0)
                self.assertEqual(result["ideal_path"], 0)

    def test_mime_is_original_response_not_tool_formatting(self):
        for media, source in (
            ("text/markdown; charset=utf-8", "markdown"),
            ("text/html; charset=UTF-8", "html_parse"),
            ("", "unknown"),
        ):
            with self.subTest(media=media):
                self.assertEqual(classify(TABLE | {"media_type": media})["data_source"], source)

    def test_no_implicit_complete_history(self):
        for trial in (
            {"prompt": "P0", "events": [DATA]},
            {"prompt": "P0", "events": [], "complete": True},
            {"prompt": "P0", "events": [SPEC, DATA], "complete": False},
        ):
            with self.subTest(trial=trial):
                result = classify_path(trial)
                self.assertEqual(result["first_discovery"], "unknown")
                self.assertEqual(result["path_known"], 0)
                self.assertIsNone(result["ideal_path"])

    def test_bad_provenance_or_result_after_write_is_unknown(self):
        for write in (
            WRITE | {"sources": ["data", "missing"]},
            WRITE | {"sources": ["spec"]},
            WRITE | {"start": 2.4},
        ):
            with self.subTest(write=write):
                self.assertEqual(classify(SPEC, DATA, write)["data_source"], "unknown")

    def test_invalid_trace_cannot_receive_credit(self):
        for events in (
            [DATA, DATA],
            [SPEC | {"delivered": 0}],
            [DATA | {"start": float("nan")}],
            [WRITE, WRITE | {"id": "another"}],
            [WRITE | {"sources": "data"}],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                classify(*events)
