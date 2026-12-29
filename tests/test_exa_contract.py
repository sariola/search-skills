"""Exercise the same request and response examples as the built MCP server."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import exa

FIX = json.loads(Path(__file__).with_name("exa_contract.json").read_text())


class ExaContract(unittest.TestCase):
    def setUp(self):
        for name, result in [("_get_api_key", "offline"), ("_request", FIX["response"])]:
            p = patch.object(exa, name, return_value=result)
            self.addCleanup(p.stop)
            self.request = p.start()

    def test_invalid_timeout_never_creates_a_run(self):
        self.request.return_value = FIX["completed"]
        for timeout in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(exa.ExaBadRequestError):
                exa.agent("q", timeout=timeout)
        self.request.assert_not_called()

    def test_timeout_identifies_existing_run(self):
        self.request.side_effect = [{"id":"r","status":"queued"}, {"id":"r","status":"running"}]
        with patch("time.monotonic", side_effect=[10, 10, 15, 15]), patch("time.sleep"):
            with self.assertRaises(exa.ExaTimeoutError) as ctx:
                exa.agent("q", timeout=2)
        self.assertEqual((ctx.exception.run_id, ctx.exception.last_status), ("r", "running"))
        self.assertIn("agent_get", str(ctx.exception))
        self.assertEqual([c.args[:2] for c in self.request.call_args_list],
                         [("POST","/agent/runs"), ("GET","/agent/runs/r")])

    def test_transport_failure_preserves_run_id(self):
        self.request.side_effect = [{"id":"r","status":"queued"}, exa.ExaServerError("server error")]
        with self.assertRaises(exa.ExaServerError) as ctx:
            exa.agent("q")
        self.assertEqual(ctx.exception.run_id, "r")
        self.assertEqual(ctx.exception.last_status, "queued")

    def test_browse_and_budget(self):
        self.request.return_value = FIX["completed"]
        for effort in ("ultra", "auto"):
            run = exa.agent("q", effort=effort, browse=True, max_cost_dollars=1.5)
            body = self.request.call_args.kwargs["json_body"]
            self.assertIs(body["browse"], True)
            self.assertEqual(body["budget"], {"maxCostDollars":1.5})
            self.assertEqual(run.browse_cost, 0.25)
            self.assertEqual(run.cost, 0.9)
        exa.agent("q", effort="high", max_cost_dollars=1.5)
        self.assertNotIn("browse", self.request.call_args.kwargs["json_body"])

    def test_browse_cannot_be_silently_disabled(self):
        self.request.return_value = FIX["completed"]
        for options in (dict(effort="high", browse=True), dict(browse="false"), dict(effort="max")):
            with self.assertRaises(exa.ExaBadRequestError):
                exa.agent("q", **options)
        self.request.assert_not_called()

    def test_stop_request_has_no_beta_dependency(self):
        exa.agent_stop("r")
        self.assertEqual(self.request.call_args.args[:2], ("POST","/agent/runs/r/stop"))
        self.assertIsNone(self.request.call_args.kwargs.get("json_body"))
        self.assertFalse(self.request.call_args.kwargs.get("extra_headers"))

    def test_invalid_snapshots_never_hit_the_network(self):
        for date in FIX["invalidDates"]:
            with self.subTest(date=date), self.assertRaises(exa.ExaBadRequestError):
                exa.search("q", snapshot_as_of=date)
        for kw in (dict(max_age_hours=0), dict(livecrawl="never"), dict(livecrawl_timeout=1),
                   dict(subpages=1), dict(subpage_target="source")):
            with self.subTest(options=kw), self.assertRaises(exa.ExaBadRequestError):
                exa.fetch_snapshot(["https://example.com"], snapshot_as_of="2026-01-01", **kw)
        for options in (dict(max_age_hours=-1), dict(search_type="deep"), dict(search_type="deep-reasoning")):
            with self.assertRaises(exa.ExaBadRequestError):
                exa.search("q", snapshot_as_of="2026-01-01", **options)
        self.request.assert_not_called()

    def test_snapshot_warning_shown_with_results(self):
        self.request.return_value = {"warnings":[{"code":"IGNORED_FIELD","path":"/startPublishedDate","message":"ignored"}]}
        with self.assertWarns(exa.ExaWarning):
            text = exa.run("q", snapshot_as_of="2024-02-29", start_published_date="2024-01-01")
        self.assertIn("IGNORED_FIELD", text)

    def test_decisions_preserve_answers_and_refusals(self):
        for search in (exa.search_lite, exa.search):
            result = search("q", decisions=FIX["decisions"], with_highlights=True)
            sent = self.request.call_args.kwargs
            self.assertEqual(sent["json_body"]["decisions"], FIX["decisions"])
            self.assertIs(sent["json_body"]["contents"]["highlights"], True)
            self.assertFalse(sent.get("extra_headers"))
            self.assertEqual(result.decisions, FIX["response"]["decisions"])
            self.assertEqual(result.to_agent()["decisions"], result.decisions)
            self.assertEqual(result.to_meta()["decisions"], result.decisions)
        text = exa.run("q", decisions=FIX["decisions"], output_schema={"type":"text"})
        self.assertIn("refusal", text)
        self.assertEqual(self.request.call_args.kwargs["json_body"]["outputSchema"], {"type":"text"})

    def test_invalid_decisions_are_local_errors(self):
        q = {"type":"noul","instructions":"?"}
        for questions in FIX["invalidQuestions"] + [
            {str(i):q for i in range(101)}, {"a":dict(q,instructions="x"*5000)},
            {str(i):dict(q,instructions="x"*4000) for i in range(4)}]:
            with self.assertRaises(exa.ExaBadRequestError):
                exa.search("q", decisions={"questions":questions})
        with self.assertRaises(exa.ExaBadRequestError):
            exa.search("q", decisions=FIX["decisions"], compliance="hipaa")
        self.request.assert_not_called()

    def test_create_timeout_never_advises_duplicate_submit(self):
        self.request.side_effect = exa.ExaTimeoutError("increase timeout and retry", phase="read")
        with self.assertRaises(exa.ExaTimeoutError) as ctx:
            exa.agent("q")
        self.request.assert_called_once()
        self.assertIn("agent_list()", str(ctx.exception))
        self.assertEqual(ctx.exception.phase, "read")

    def test_creation_consumes_wait_budget(self):
        self.request.return_value = {"id":"r","status":"queued"}
        with patch("time.monotonic", side_effect=[10, 12]):
            with self.assertRaises(exa.ExaTimeoutError) as ctx:
                exa.agent("q", timeout=1)
        self.request.assert_called_once()
        self.assertEqual(ctx.exception.run_id, "r")

    def test_invalid_poll_interval_is_rejected_before_billing(self):
        self.request.return_value = FIX["completed"]
        for interval in ("slow", float("nan"), -1):
            with self.assertRaises(exa.ExaBadRequestError):
                exa.agent("q", poll_interval=interval)
        self.request.assert_not_called()

    def test_stream_keeps_decision_data_and_cutoff(self):
        with patch.object(exa, "_open_stream") as stream:
            resp = stream.return_value.__enter__.return_value
            resp.status_code = 200
            resp.iter_lines.return_value = ["data: " + json.dumps(dict(FIX["response"], type="results")), "data: [DONE]"]
            result = list(exa.stream_search("q", output_schema={"type":"text"}, decisions=FIX["decisions"],
                                            snapshot_as_of="2024-02-29"))[-1]
        body = stream.call_args.kwargs["json_body"]
        self.assertEqual(body["decisions"], FIX["decisions"])
        self.assertEqual(body["contents"]["snapshotAsOf"], "2024-02-29")
        self.assertEqual(result["decisions"], FIX["response"]["decisions"])

    def test_invalid_search_snapshot_precedes_deprecation_warning(self):
        with self.assertRaises(exa.ExaBadRequestError):
            exa.search("q", livecrawl="always", snapshot_as_of="2024-02-29")
        self.request.assert_not_called()

    def test_total_decision_limits(self):
        questions = {str(i): {"type":"noul", "instructions":"Hello"} for i in range(100)}
        exa.search("q", decisions={"questions":questions})
        self.assertEqual(self.request.call_args.kwargs["json_body"]["decisions"]["questions"], questions)
