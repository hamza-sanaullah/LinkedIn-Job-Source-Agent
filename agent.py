"""Coordinate extraction and discovery for one LinkedIn posting."""

from .crawler import ChainedCrawler
from .discovery import DiscoverySession
from .models import ProviderError
from .ranker import KimiRanker
from .renderer import ScrapingBeeRenderer
from .search import TavilySearch
from .urls import canonical_linkedin_url
from .web import fetch_page


class SourceAgent:
    def __init__(self, settings, crawler=None, search=None, fetch=fetch_page, ranker=None, renderer=None):
        self.crawler = crawler or ChainedCrawler(settings)
        self.search = search or TavilySearch(settings)
        self.fetch = fetch
        self.ranker = ranker or KimiRanker(settings)
        self.renderer = renderer if renderer is not None else ScrapingBeeRenderer(settings)

    def run(self, url, on_event=None):
        result = {
            "input_linkedin_url": canonical_linkedin_url(url), "job": None,
            "official_company_website": None, "careers_page_url": None,
            "company_jobs_list_url": None, "job_application_url": None,
            "job_match_status": "not_found_on_board", "title_match_pct": None,
            "description_match_pct": None, "similar_jobs": [],
            "status": "not_found", "confidence": "low", "evidence": [], "warnings": [],
        }
        if on_event:
            on_event({"type": "stage", "stage": "apify",
                      "message": "Extracting job details from LinkedIn via Apify..."})
        try:
            job = self.crawler.extract(url)
        except ValueError as exc:
            result["status"] = "invalid_input"
            result["reason"] = "The input is not a supported LinkedIn job URL."
            result["warnings"].append(str(exc))
            if on_event:
                on_event({"type": "result", "result": result})
            return result
        except ProviderError as exc:
            result["status"] = "crawler_error"
            result["reason"] = str(exc)
            result["failure_category"] = (
                "crawler_no_data" if "no matching job" in str(exc).lower()
                else "provider_rate_limit" if "429" in str(exc)
                else "crawler_error"
            )
            result["warnings"].append(str(exc))
            if on_event:
                on_event({"type": "result", "result": result})
            return result
        result["job"] = job.to_dict()
        if on_event:
            on_event({"type": "apify_done", "job": result["job"],
                      "message": f"Apify extracted: {job.title} at {job.company}"})
        if job.closed is True:
            result["evidence"].append({"source": "apify", "url": url, "detail": "Posting marked closed"})
        result = DiscoverySession(
            job, self.search, self.ranker, self.fetch, result,
            on_event=on_event, renderer=self.renderer,
        ).run()
        if job.closed is True and result["status"] == "not_found":
            result["status"] = "closed"
        if on_event:
            on_event({"type": "result", "result": result})
        return result
