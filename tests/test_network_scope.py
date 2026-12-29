import unittest
from unittest.mock import patch

from product2.http_client import request_json
from product2.models import ProviderError
from product2.search import TavilySearch
from product2.urls import https_url
from product2.web import PageError, fetch_page


class NetworkScopeTests(unittest.TestCase):
    def test_blocked_destination_never_resolves(self):
        url = "https://api.braintrust.dev/endpoint"
        self.assertEqual(https_url(url), "")
        with patch("product2.web.public_addresses") as resolve:
            with self.assertRaises(PageError):
                fetch_page(url)
            resolve.assert_not_called()

    def test_credentials_cannot_be_sent_to_other_hosts(self):
        with patch("urllib.request.build_opener") as opener:
            with self.assertRaises(ProviderError):
                request_json("https://example.com/api", "test-secret", {}, "Kimi", 1)
            opener.assert_not_called()

    def test_extract_blocks_destination_before_sdk_call(self):
        from types import SimpleNamespace

        search = TavilySearch(SimpleNamespace(tavily_key="test-key"))
        with self.assertRaises(PageError):
            search.extract_page("https://api.braintrust.dev/endpoint")
