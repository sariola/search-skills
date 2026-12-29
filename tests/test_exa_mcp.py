"""Offline contract checks against the built Exa MCP."""
import json

from tests.mcp_harness import HERE, McpCase

FIX = json.loads((HERE / "exa_contract.json").read_text())


class ExaMcp(McpCase):
    def test_schemas(self):
        tools = {t["name"]:t["inputSchema"]["properties"] for t in self.rpc("tools/list",{})["tools"]}
        for name in ("exa_search","exa_search_lite","exa_search_near"):
            self.assertIn("decisions", tools[name])
        self.assertIn("browse", tools["exa_agent"])
        self.assertNotIn("reason", tools["exa_agent_stop"])
        self.assertTrue(tools["exa_search"]["highlightsDynamic"]["deprecated"])

    def test_poll_recovery(self):
        for query, status in (("slow","running"), ("offline","queued")):
            with self.subTest(query=query):
                data, text = self.call("agent", query=query, timeout=0.1)
                self.assertEqual([r["path"] for r in self.sent], ["/agent/runs","/agent/runs/r"])
                self.assertEqual((data["runId"], data["lastStatus"]), ("r", status))
                self.assertIn("exa_agent_get", text)

    def test_no_paid_request_with_invalid_options(self):
        for kw in (dict(timeout=0), dict(timeout=-1), dict(timeout=True), dict(effort="max"),
                   dict(browse="false"), dict(effort="minimal",browse=True), dict(maxCostDollars=0.9)):
            with self.subTest(kw=kw):
                self.rejected("agent",query="q",**kw)

    def test_browse_and_cost(self):
        data, text = self.call("agent", query="q", browse=True, effort="auto", maxCostDollars=1.5)
        self.assertFalse(data.get("error"), text)
        body = self.sent[0]["body"]
        self.assertIs(body["browse"], True)
        self.assertEqual(body["budget"], {"maxCostDollars":1.5})
        self.assertEqual(data["costDollars"], {"total":0.9,"browse":0.25})
        self.assertIn("0.25", text)
        self.call("agent",query="q",effort="high",maxCostDollars=2)
        self.assertNotIn("browse", self.sent[0]["body"])

    def test_stop(self):
        self.call("agent_stop",runId="r")
        self.assertEqual(self.sent,[{"path":"/agent/runs/r/stop","beta":None}])

    def test_snapshot_guards(self):
        for date in FIX["invalidDates"]:
            with self.subTest(date=date):
                self.rejected("search",query="q",snapshotAsOf=date)
        for kw in (dict(maxAgeHours=0),dict(subpages=1),dict(livecrawl="always"),dict(livecrawlTimeout=100)):
            with self.subTest(kw=kw):
                self.rejected("fetch",urls=["https://example.com"],snapshotAsOf="2024-02-29",**kw)
        self.rejected("search",query="q",snapshotAsOf="2026-01-01",searchType="deep")
        self.rejected("fetch_snapshot",urls=["https://example.com"],snapshotAsOf="2026-01-01",maxAgeHours=-1)

    def test_ignored_dates(self):
        data,text = self.call("search",query="dates",startPublishedDate="2024-01-01",snapshotAsOf="2024-02-29")
        self.assertIn("IGNORED_FIELD", text)
        self.assertEqual(data["warnings"][0]["path"], "/startPublishedDate")

    def test_decisions_and_general_availability_highlights(self):
        for tool,kw in (("search",{"outputSchema":{"type":"text"}}),("search_lite",{}),("search_near",{"userLocation":"fi"})):
            with self.subTest(tool=tool):
                data,text = self.call(tool,query="q",withHighlights=True,decisions=FIX["decisions"],**kw)
                self.assertEqual(self.sent[0]["body"]["decisions"],FIX["decisions"])
                self.assertIs(self.sent[0]["body"]["contents"]["highlights"],True)
                self.assertIsNone(self.sent[0]["beta"])
                self.assertEqual(data["decisions"],FIX["response"]["decisions"])
                self.assertIn("refusal",text)

    def test_invalid_decisions(self):
        for questions in FIX["invalidQuestions"]:
            with self.subTest(questions=questions):
                self.rejected("search_lite", query="q", decisions={"questions":questions})
        self.rejected("search", query="q", decisions=FIX["decisions"], compliance="hipaa")

    def test_create_failure_suggests_listing(self):
        data, text = self.call("agent", query="lost")
        self.assertTrue(data["error"])
        self.assertIn("exa_agent_list",text)
        self.assertEqual(len(self.sent),1)

    def test_legacy_highlights_are_explicit_only(self):
        self.call("search", query="q", highlightsDynamic=True)
        self.assertEqual(self.sent[0]["body"]["contents"]["highlights"], {"dynamic":True})
        self.assertEqual(self.sent[0]["beta"],"dynamic-highlights-2026-08-28")

    def test_decision_limits(self):
        q = {"type":"noul","instructions":"test"}
        self.rejected("search", query="q", decisions={"questions":{str(i):q for i in range(101)}})
        self.rejected("search", query="q", decisions={"questions":{"q":dict(q,instructions="a"*5000)}})
        self.rejected("search", query="q", decisions={"decisionPrompt":" ", "questions":{"q":q}})
