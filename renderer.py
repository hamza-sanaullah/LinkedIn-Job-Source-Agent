"""ScrapingBee headless-browser rendering adapter for JavaScript/SPA pages."""

import re
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

from .http_client import NoRedirect
from .urls import blocked_host, board_from_observed, https_url
from .web import Page, PageError, PageParser


class ScrapingBeeRenderer:
    ENDPOINT = "https://app.scrapingbee.com/api/v1/"

    def __init__(self, settings):
        self.api_key = getattr(settings, "scrapingbee_key", "")

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def render_page(self, url: str, wait_ms: int = 2500, timeout: int = 35) -> Page:
        """Render a public HTTPS URL with JavaScript via ScrapingBee."""
        if not self.api_key:
            raise PageError("ScrapingBee credential is missing")
        target = https_url(url)
        if not target or blocked_host(urlsplit(target).hostname):
            raise PageError("Destination is outside the approved network scope")

        params = urlencode({
            "api_key": self.api_key,
            "url": target,
            "render_js": "true",
            "wait": str(wait_ms),
        })
        api_url = f"{self.ENDPOINT}?{params}"
        request = urllib.request.Request(api_url, headers={"Accept": "text/html"})

        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
                raw = response.read(4_000_000)
                final_url = response.headers.get("Spb-Resolved-Url") or target
                status_header = response.headers.get("Spb-Initial-Status-Code")
        except urllib.error.HTTPError as exc:
            # Never include the request URL (which contains api_key) in errors.
            raise PageError(f"ScrapingBee returned HTTP {exc.code}") from None
        except (OSError, ValueError, urllib.error.URLError):
            raise PageError("ScrapingBee render request failed") from None

        if status_header and status_header.isdigit() and int(status_header) >= 400:
            raise PageError(f"Target page returned HTTP {status_header} via ScrapingBee")

        html = raw.decode("utf-8", errors="replace")
        parser = PageParser(final_url)
        parser.feed(html)
        for embedded in re.findall(r"https?://[^\s\"'<>\\]+", html.replace("\\/", "/")):
            embedded = embedded.rstrip("),;}")
            if board_from_observed(embedded) and not any(u == embedded for u, _ in parser.links):
                parser.links.append((embedded, "Embedded jobs board"))
        return Page(
            final_url,
            [target, final_url] if final_url.rstrip("/") != target.rstrip("/") else [target],
            " ".join(parser.title),
            " ".join(parser.words),
            parser.links,
            method="scrapingbee",
        )
