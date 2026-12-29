import threading
import unittest
from unittest.mock import patch

import httpx
import brave
import exa


class BraveTransport(unittest.TestCase):
    def request(self, responses, retries=0):
        with patch.object(brave, "_get_api_key", return_value="offline"), \
             patch.object(brave, "_http") as http, patch("time.sleep") as sleep:
            self.sleep = sleep
            self.get = http.return_value.get
            self.get.side_effect = responses
            return brave._request("/local", {"q":"sample"}, 1, fallback="/web", retries=retries)

    def test_rate_limit_waits_before_primary_retry_without_web_fallback(self):
        data = self.request([httpx.Response(429, headers={"Retry-After":"2"}),
                             httpx.Response(200, json={"results":[]})], retries=1)
        self.assertNotIn("_fallback", data)
        self.sleep.assert_called_once_with(2.0)
        self.assertEqual([c.args[0] for c in self.get.call_args_list], [brave.DEFAULT_API_URL+"/local"] * 2)

    def test_definitive_errors_do_not_call_another_endpoint(self):
        for status, body, category in (
            (401, {}, "auth"), (403, {}, "auth"), (422, {"error":"invalid"}, "param"),
            (400, {"error":{"code":"OPTION_NOT_IN_PLAN"}}, "plan"),
            (429, {"error":{"code":"RATE_LIMITED"}}, "rate_limit"),
        ):
            with self.subTest(status=status), self.assertRaises(brave.BraveError) as ctx:
                self.request([httpx.Response(status, json=body), httpx.Response(200, json={})])
            self.assertEqual(ctx.exception.category, category)
            self.get.assert_called_once()

    def test_malformed_fallback_preserves_original_failure(self):
        with self.assertRaises(brave.BraveError) as ctx:
            self.request([httpx.Response(503), httpx.Response(200, json=[])])
        self.assertIn("503", str(ctx.exception))

    def test_primary_search_requires_a_json_object(self):
        for body in ([], "oops", False):
            with self.subTest(body=body), self.assertRaises(brave.BraveError) as ctx:
                self.request([httpx.Response(200, json=body)])
            self.assertEqual(ctx.exception.category, "http")

    def test_quota_on_web_fallback_stops_the_primary_retry_loop(self):
        with self.assertRaises(brave.BraveError) as ctx:
            self.request([httpx.Response(503), httpx.Response(429, headers={"Retry-After": "45"})],
                         retries=2)
        self.assertEqual(ctx.exception.category, "rate_limit")
        self.assertEqual(ctx.exception.retry_after_seconds, 45)
        self.sleep.assert_not_called()
        self.assertEqual(self.get.call_count, 2)

    def test_long_delay_never_retries_early(self):
        limited = httpx.Response(429, headers={"Retry-After": "31"})
        with self.assertRaises(brave.BraveError) as ctx:
            self.request([limited, httpx.Response(200, json={})], retries=1)
        self.assertEqual(ctx.exception.retry_after_seconds, 31)
        self.sleep.assert_not_called()
        self.get.assert_called_once()

        with patch.object(exa, "_http") as http, patch("time.sleep") as sleep:
            http.return_value.request.return_value = limited
            with self.assertRaises(exa.ExaRateLimitError) as ctx:
                exa._request("GET", "/monitors", "fixture")
            self.assertEqual(ctx.exception.retry_after_seconds, 31)
            sleep.assert_not_called()
            http.return_value.request.assert_called_once()

    def test_retry_after_date_and_invalid_header(self):
        for client in (exa, brave):
            with self.subTest(provider=client.__name__), patch("time.time", return_value=0):
                response = httpx.Response(429, headers={"Retry-After": "Thu, 01 Jan 1970 00:01:00 GMT"})
                self.assertEqual(client._retry_after_seconds(response, None), 60)
                for header in ("-1", "NaN", "inf", "unknown"):
                    response.headers["Retry-After"] = header
                    self.assertIsNone(client._retry_after_seconds(response, None))


class ExaTransport(unittest.TestCase):
    def test_search_rejects_redirects_and_json_arrays(self):
        for status, body in ((302, {}), (200, [])):
            with self.subTest(status=status), patch.object(exa, "_http") as http:
                http.return_value.request.return_value = httpx.Response(status, json=body)
                with self.assertRaises(exa.ExaError):
                    exa._request("POST", "/search", "fixture")
                http.return_value.request.assert_called_once()

    def test_api_request_never_follows_a_redirect_with_the_key(self):
        def redirect(request):
            seen.append(request.url.host)
            if len(seen) == 1:
                return httpx.Response(302, headers={"location": "https://example.org/"})
            return httpx.Response(200, json={})

        for token in (None, exa.CancelToken()):
            seen = []
            factory = "_one_shot_client" if token else "_http"
            with self.subTest(factory=factory), httpx.Client(
                transport=httpx.MockTransport(redirect), follow_redirects=True
            ) as client, patch.object(exa, factory, return_value=client):
                if token:
                    self.addCleanup(token.cancel)
                with self.assertRaises(exa.ExaError):
                    exa._request("GET", "/x", "fixture", cancel=token)
                self.assertEqual(seen, ["api.exa.ai"])

    def test_completed_calls_and_streams_release_cancel_handlers(self):
        token = exa.CancelToken()
        self.addCleanup(token.cancel)
        before = set(threading.enumerate())
        with patch.object(exa, "_one_shot_client") as make:
            client = make.return_value
            client.request.return_value = httpx.Response(200, json={})
            client.stream.return_value.__enter__.return_value = httpx.Response(200)
            exa._request("GET", "/x", "fixture", cancel=token)
            with exa._open_stream("POST", "https://api.exa.ai/answer",
                                  json_body={}, headers={}, timeout=1, cancel=token):
                pass
            self.assertFalse([t for t in set(threading.enumerate()) - before if t.name == "exa-cancel"])
            token.cancel()
            self.assertEqual(client.close.call_count, 2)

    def test_cancel_during_retry_delay_stops_before_a_second_request(self):
        token = exa.CancelToken()

        def during_wait(seconds):
            self.assertEqual(seconds, 3)
            token.cancel("no more retries")
            return True

        with patch.object(exa, "_one_shot_client") as make, patch.object(token, "wait", during_wait):
            client = make.return_value
            client.request.return_value = httpx.Response(429, headers={"Retry-After": "3"})
            with self.assertRaisesRegex(exa.ExaCancelledError, "no more retries"):
                exa._request("GET", "/x", "fixture", cancel=token)
            client.request.assert_called_once()

    def test_stream_reports_rate_limit_before_reading_the_body(self):
        response = httpx.Response(429, headers={"Retry-After": "42"},
                                  stream=httpx.ByteStream(b"busy"))
        with patch.object(exa.httpx, "stream") as stream:
            stream.return_value.__enter__.return_value = response
            with self.assertRaises(exa.ExaRateLimitError) as ctx:
                with exa._open_stream("POST", "https://api.exa.ai/answer",
                                      json_body={}, headers={}, timeout=1):
                    self.fail("handed an error response to the SSE reader")
            self.assertEqual(ctx.exception.retry_after_seconds, 42)
