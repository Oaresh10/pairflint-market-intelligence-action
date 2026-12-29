import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pairflint_action import ActionError, Apify, export_dataset, execute, parse_config, wait_for_run


class FakeClient:
    instances = []
    def __init__(self, token):
        assert token == "fake-token"
        self.calls = []
        self.instances.append(self)

    def start(self, payload, cap, seconds):
        self.calls.append((payload, cap, seconds))
        return {"id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "dataset1"}

    def dataset_page(self, dataset_id, offset):
        self.calls.append((dataset_id, offset))
        pages = [
            [{"type": "page", "title": "Test"}, {"type": "product", "price": 100}],
            [{"type": "summary", "errors": 0, "chargeLimitReached": False,
              "completeWithinConfiguredScope": True}],
        ]
        return (pages[0] if offset == 0 else pages[1] if offset == 2 else []), 3


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = {
            "PAIRFLINT_TOKEN": "fake-token",
            "PAIRFLINT_INPUT": json.dumps({"mode": "crawl", "startUrls": [{"url": "https://example.com"}]}),
            "PAIRFLINT_MAX_CHARGE": "0.25", "PAIRFLINT_TIMEOUT": "120",
            "GITHUB_WORKSPACE": self.tmp.name, "GITHUB_OUTPUT": str(self.root / "outputs"),
            "PAIRFLINT_OUTPUT_PATH": "results/data.json",
        }

    def test_successful_paginated_export(self):
        out = execute(self.env, FakeClient)
        self.assertEqual(out["complete"], "true")
        self.assertEqual(out["result-count"], "3")
        self.assertEqual(out["results-path"], "results/data.json")
        self.assertEqual(json.loads((self.root / "results/data.json").read_text())[1]["price"], 100)
        self.assertEqual(FakeClient.instances[-1].calls[0][1:], ("0.25", 120))
        self.assertEqual(FakeClient.instances[-1].calls[1:], [("dataset1", 0), ("dataset1", 2), ("dataset1", 3)])
        self.assertNotIn("fake-token", (self.root / "outputs").read_text())

    def test_bad_input_and_cap(self):
        for bad in ("NaN", "Infinity", "-1", "0", "1001"):
            with self.subTest(bad=bad), self.assertRaises(ActionError):
                parse_config({**self.env, "PAIRFLINT_MAX_CHARGE": bad})
        with self.assertRaises(ActionError):
            parse_config({**self.env, "PAIRFLINT_INPUT": "[]"})

    def test_path_escape(self):
        for path in ("../outside.json", "/tmp/abc.json", "filename\noutput.json"):
            with self.subTest(path=path), self.assertRaises(ActionError):
                parse_config({**self.env, "PAIRFLINT_OUTPUT_PATH": path})

    def test_monitor_input_requires_snapshot(self):
        with self.assertRaises(ActionError):
            parse_config({**self.env, "PAIRFLINT_INPUT": '{"mode":"monitor","startUrls":[{"url":"https://example.com/"}]}'})

    def test_cost_cap_and_auth_api_contract(self):
        client = Apify("fake-token")
        with patch.object(client, "request", return_value=({"data":{"id":"run1"}}, {})) as req:
            client.start({"mode":"crawl"}, "0.25", 120)
        method, endpoint, query, payload = req.call_args.args
        self.assertEqual(method, "POST")
        self.assertIn("oaresh~pairflint-website-market-intelligence-scraper", endpoint)
        self.assertEqual(query["maxTotalChargeUsd"], "0.25")
        self.assertEqual(query["timeout"], 120)
        self.assertEqual(query["forcePermissionLevel"], "LIMITED_PERMISSIONS")

    def test_partial_results_flagged(self):
        class Partial:
            def dataset_page(self, dataset_id, offset):
                return ([{"type":"summary","errors":0,"chargeLimitReached":True,"completeWithinConfiguredScope":False}] if offset == 0 else []), 1
        count, complete = export_dataset(Partial(), "ds", self.root/"partial.json")
        self.assertEqual(count, 1)
        self.assertFalse(complete)

    def test_underreported_total_does_not_discard_rows(self):
        class UnderreportedPagination:
            def dataset_page(self, dataset_id, offset):
                pages = {
                    0: [{"type": "page", "title": "example"}, {"type": "summary",
                        "errors": 0, "chargeLimitReached": False, "completeWithinConfiguredScope": True}],
                    2: [],
                }
                return pages[offset], 1
        count, complete = export_dataset(UnderreportedPagination(), "ds", self.root/"under.json")
        self.assertEqual(count, 2)
        self.assertTrue(complete)
        self.assertEqual(len(json.loads((self.root/"under.json").read_text())), 2)

    def test_total_equal_to_first_page_does_not_stop_early(self):
        class StaleTotal:
            def dataset_page(self, dataset_id, offset):
                pages = {0: [{"type": "page"}], 1: [{"type": "summary",
                    "errors": 0, "chargeLimitReached": False, "completeWithinConfiguredScope": True}], 2: []}
                return pages[offset], 1
        count, complete = export_dataset(StaleTotal(), "ds", self.root/"stale.json")
        self.assertEqual(count, 2)
        self.assertTrue(complete)

    def test_empty_page_is_error_when_header_says_more(self):
        class BadPagination:
            def dataset_page(self, dataset_id, offset):
                return [], 2
        with self.assertRaises(ActionError):
            export_dataset(BadPagination(), "ds", self.root/"no.json")
        self.assertFalse((self.root/"no.json").exists())
        self.assertEqual(list(self.root.glob(".pairflint-*")), [])

    def test_timeout_attempts_abort(self):
        class Slow:
            aborted = False
            def abort(self, _): self.aborted = True
        c = Slow()
        clock_values = iter([0, 200])
        with self.assertRaises(ActionError):
            wait_for_run(c, {"id":"run1","status":"RUNNING"}, 120, clock=lambda:next(clock_values), pause=lambda _:None)
        self.assertTrue(c.aborted)

    def test_failed_run_rejected(self):
        with self.assertRaises(ActionError):
            wait_for_run(None, {"id":"run1","status":"FAILED"}, 120)

    def test_no_redirect(self):
        from pairflint_action import NoRedirect
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example/"))


if __name__ == "__main__":
    unittest.main()
