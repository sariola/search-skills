"""Both search servers must expose recoverable transport errors to the caller."""
from tests.mcp_harness import McpCase


class SearchErrors:
    def test_authenticated_fetch_disables_automatic_redirects(self):
        data, _ = self.call(self.search, query="redirect")
        self.assertFalse(data.get("error"))

    def test_throttle_carries_delay_with_no_retry(self):
        data, text = self.call(self.search, query="limit")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(data["category"], "rate_limit")
        self.assertEqual(data["retryAfterSeconds"], 31)
        self.assertIn("31", text)

    def test_invalid_delay_is_not_an_immediate_retry(self):
        data, _ = self.call(self.search, query="limit-invalid")
        self.assertEqual(data["category"], "rate_limit")
        self.assertNotIn("retryAfterSeconds", data)

    def test_empty_204_is_not_a_search_result(self):
        data, _ = self.call(self.search, query="no-body")
        self.assertEqual(data["category"], "http")

    def test_non_json_validation_error(self):
        data, _ = self.call(self.search, query="invalid-param")
        self.assertEqual(data["category"], "bad_request")

    def test_array_is_not_a_valid_search_response(self):
        data, _ = self.call(self.search, query="array")
        self.assertEqual(data["category"], "http")

    def test_timeout_covers_the_response_body(self):
        data, _ = self.call(self.search, query="wait-body", requestTimeout=0.05)
        self.assertEqual(data["category"], "timeout")
        # A failed read must release the queue for the next call.
        data, _ = self.call(self.search, query="ok")
        self.assertFalse(data.get("error"))

    def test_invalid_json_cannot_be_a_successful_empty_search(self):
        data, text = self.call(self.search, query="bad-json")
        self.assertEqual(data["category"], "http")
        self.assertNotIn("<html>", text)

    def test_timeout_rejected_before_fetch(self):
        for value in (0, -1, 601, True, "bad"):
            with self.subTest(value=value):
                self.rejected(self.search, query="q", requestTimeout=value)


class BraveErrors(SearchErrors, McpCase):
    provider = "brave"
    env_key = "BRAVE_SEARCH_API_KEY"
    search = "web_search"

    def test_timeout_exposed_on_every_search_tool(self):
        tools = self.rpc("tools/list", {})["tools"]
        for tool in tools:
            self.assertIn("requestTimeout",tool["inputSchema"]["properties"],tool["name"])

    def test_plan_has_priority_over_auth_metadata(self):
        data, _ = self.call(self.search, query="plan")
        self.assertEqual(data["category"], "plan")

    def test_server_status_has_priority_over_generic_api_code(self):
        data, _ = self.call(self.search, query="unavailable")
        self.assertEqual(data["category"], "server")


class ExaErrors(SearchErrors, McpCase):
    search = "search"


class PlaceholderBrave(McpCase):
    provider = "brave"
    env_key = "BRAVE_SEARCH_API_KEY"
    env_value = "$BRAVE_SEARCH_API_KEY"

    def test_placeholder_is_not_sent(self):
        data, _ = self.call("web_search", query="ok")
        self.assertEqual(self.sent, [])
        self.assertEqual(data["category"], "auth")


class PlaceholderExa(McpCase):
    env_value = "$EXA_API_KEY"

    def test_placeholder_is_not_sent(self):
        data, _ = self.call("search", query="ok")
        self.assertEqual(self.sent, [])
        self.assertEqual(data["category"], "auth")


class BraveCancellation(McpCase):
    provider = "brave"
    env_key = "BRAVE_SEARCH_API_KEY"

    def test_in_flight_fetch_observes_cancellation(self):
        import json
        import time

        request = {"jsonrpc":"2.0", "id":101, "method":"tools/call",
                   "params":{"name":"brave_web_search","arguments":{"query":"abort"}}}
        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()
        deadline = time.monotonic() + 2
        while not self.log.stat().st_size and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(self.log.stat().st_size)
        self.rpc("notifications/cancelled", {"requestId":101, "reason":"test cancellation"}, notify=True)
        while "aborted" not in self.log.read_text() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn("aborted",self.log.read_text())
