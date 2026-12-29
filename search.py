"""Tavily search adapter. Search results are leads for independent verification."""

import re
from urllib.parse import urlsplit

from .models import ProviderError
from .urls import blocked_host
from .web import Page, PageError


NOISE_DOMAINS = [
    "linkedin.com", "indeed.com", "glassdoor.com", "ziprecruiter.com",
    "adzuna.com", "bebee.com", "talents.vaia.com", "jobstore.com", "devsunite.com",
]


class TavilySearch:
    def __init__(self, settings):
        self.api_key = settings.tavily_key

    def search(self, query: str, domains=None, exclude_domains=None) -> list[dict]:
        if not self.api_key:
            raise ProviderError("Tavily credential is missing")

        for attempt in range(2):
            try:
                from tavily import TavilyClient

                client = TavilyClient(api_key=self.api_key, api_base_url="https://api.tavily.com")
                options = {}
                if domains:
                    options["include_domains"] = domains
                else:
                    options["exclude_domains"] = (
                        NOISE_DOMAINS if exclude_domains is None else exclude_domains
                    )
                response = client.search(
                    query=query,
                    search_depth="basic",
                    max_results=6,
                    include_answer=False,
                    timeout=20,
                    **options,
                )
                return [
                    row for row in response.get("results", [])
                    if isinstance(row, dict) and row.get("url")
                ]
            except ImportError:
                raise ProviderError("Tavily SDK is missing. Run uv sync.") from None
            except Exception:
                if attempt == 0:
                    continue
                # SDK exceptions can contain request details. Keep credentials out of responses.
                raise ProviderError("Tavily search failed. Check credentials, quota and connectivity.") from None

    def search_ats(self, company: str) -> list[dict]:
        return self.search(
            f'"{company}" careers jobs',
            domains=["jobs.ashbyhq.com", "jobs.lever.co", "boards.greenhouse.io",
                     "job-boards.greenhouse.io", "myworkdayjobs.com",
                     "jobs.smartrecruiters.com", "apply.workable.com", "jobs.jobvite.com"],
        )

    def extract_page(self, url: str) -> Page:
        """Retrieve an ATS page when direct HTTP is blocked."""
        if not self.api_key:
            raise PageError("Tavily credential is missing")
        if blocked_host(urlsplit(url).hostname):
            raise PageError("Destination is outside the approved network scope")
        try:
            from tavily import TavilyClient

            response = TavilyClient(api_key=self.api_key, api_base_url="https://api.tavily.com").extract(
                urls=[url], extract_depth="basic", timeout=20
            )
            rows = response.get("results", [])
            row = next((r for r in rows if r.get("url", "").rstrip("/") == url.rstrip("/")), None)
            content = (row or {}).get("raw_content") or ""
            if not content.strip():
                raise ValueError("No content")
            heading = re.search(r"^#+\s+(.+)$", content, re.M)
            links = [
                (target, label) for label, target in
                re.findall(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", content)
                if urlsplit(target).hostname
            ]
            # Nested Markdown links often wrap a company logo in a website link.
            seen = {target for target, _ in links}
            for target in re.findall(r"\]\((https?://[^\s)]+)\)", content):
                if target not in seen and urlsplit(target).hostname:
                    links.append((target, ""))
                    seen.add(target)
            return Page(url, [], heading.group(1) if heading else "", content, links, "tavily_extract")
        except Exception:
            raise PageError("Tavily could not retrieve the page") from None
