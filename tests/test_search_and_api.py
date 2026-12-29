import asyncio
import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from product2.api import app
from product2.models import ProviderError
from product2.search import TavilySearch


class SearchTests(unittest.TestCase):
    def test_tavily_sdk_adapter(self):
        client = Mock()
        client.search.return_value = {"results": [
            {"url": "https://example.com/careers"}, {"title": "No URL"}
        ]}
        sdk = SimpleNamespace(TavilyClient=Mock(return_value=client))
        with patch.dict(sys.modules, {"tavily": sdk}):
            result = TavilySearch(SimpleNamespace(tavily_key="test-key")).search("example careers")
        sdk.TavilyClient.assert_called_once_with(
            api_key="test-key", api_base_url="https://api.tavily.com"
        )
        from product2.search import NOISE_DOMAINS

        client.search.assert_called_once_with(
            query="example careers", search_depth="basic", max_results=6,
            include_answer=False, timeout=20, exclude_domains=NOISE_DOMAINS
        )
        self.assertEqual(result, [{"url": "https://example.com/careers"}])

    def test_sdk_failure_does_not_expose_secret(self):
        sdk = SimpleNamespace(TavilyClient=Mock(side_effect=RuntimeError("secret")))
        with patch.dict(sys.modules, {"tavily": sdk}):
            with self.assertRaises(ProviderError) as error:
                TavilySearch(SimpleNamespace(tavily_key="secret")).search("query")
        self.assertNotIn("secret", str(error.exception))


async def request_app(path, method="GET", body=b""):
    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": b"", "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 12345), "server": ("test", 80), "root_path": "",
    }
    await app(scope, receive, send)
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    content = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, content


class ApiTests(unittest.TestCase):
    def test_frontend_and_health(self):
        for path in ("/", "/assets/style.css", "/assets/app.js"):
            status, body = asyncio.run(request_app(path))
            self.assertEqual(status, 200)
            self.assertTrue(body)
        status, body = asyncio.run(request_app("/health"))
        self.assertEqual(status, 200)
        self.assertIn("apify_configured", json.loads(body))

    def test_invalid_url_does_not_call_provider(self):
        body = json.dumps({"linkedin_url": "https://example.com/"}).encode()
        status, response = asyncio.run(request_app("/api/source", "POST", body))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(response)["status"], "invalid_input")
