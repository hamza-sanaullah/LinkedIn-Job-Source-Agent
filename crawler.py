"""LinkedIn job crawler adapters (Apify + Scrapingdog chained with field enrichment)."""

import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from .http_client import NoRedirect, request_json
from .models import Job, ProviderError
from .urls import linkedin_id


def unwrap_linkedin_apply_url(url: str | None) -> str | None:
    """Extract the real employer/ATS apply URL from LinkedIn's externalApply wrapper."""
    if not url or not isinstance(url, str):
        return None
    value = url.strip()
    if not value:
        return None
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").lower()
        if host.endswith("linkedin.com") and "/externalapply/" in parts.path.lower():
            nested = parse_qs(parts.query).get("url", [""])[0]
            if nested:
                decoded = unquote(nested).strip()
                if decoded.startswith(("http://", "https://")):
                    return decoded
            return None
        return value if value.startswith(("http://", "https://")) else None
    except ValueError:
        return None


class ApifyProvider:
    def __init__(self, settings):
        self.settings = settings

    def extract(self, url: str) -> Job:
        jobs = self.extract_many([url])
        job_id = linkedin_id(url)
        if job_id not in jobs:
            raise ProviderError("Apify returned no matching job with employer details")
        return jobs[job_id]

    def extract_many(self, urls: list[str]) -> dict[str, Job]:
        """Run one actor for several URLs and retrieve its completed dataset."""
        if not 1 <= len(urls) <= 20:
            raise ValueError("Apify batches must contain 1 to 20 URLs")
        requested = {linkedin_id(url): url for url in urls}
        actor = quote(self.settings.apify_actor, safe="~")
        token = self.settings.apify_token
        response = request_json(
            f"https://api.apify.com/v2/actors/{actor}/runs",
            token, {"jobUrls": urls, "scrapeCompany": True}, "Apify", timeout=45,
        )
        run = response.get("data") or {}
        run_id = run.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9]+", run_id):
            raise ProviderError("Apify returned an invalid run ID")
        deadline = time.monotonic() + 300
        while run.get("status") in {"READY", "RUNNING", "TIMING-OUT", "ABORTING"}:
            if time.monotonic() >= deadline:
                raise ProviderError("Apify run exceeded the 300 second wait limit")
            run = request_json(
                f"https://api.apify.com/v2/actor-runs/{run_id}?waitForFinish=30",
                token, None, "Apify", timeout=40,
            ).get("data") or {}
            if run.get("status") in {"READY", "RUNNING"}:
                time.sleep(1)
        if run.get("status") != "SUCCEEDED":
            raise ProviderError(f"Apify actor run ended with status {run.get('status', 'unknown')}")
        rows = request_json(
            f"https://api.apify.com/v2/actor-runs/{run_id}/dataset/items?clean=true",
            token, None, "Apify", timeout=45,
        )
        if not isinstance(rows, list):
            raise ProviderError("Apify returned an unexpected response")
        jobs = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            job_id = str(row.get("jobId") or row.get("id") or "")
            if job_id not in requested or not row.get("title") or not row.get("company"):
                continue
            job = self.normalize(row, requested[job_id], job_id)
            if job:
                jobs[job_id] = job
        return jobs

    @staticmethod
    def normalize(row, url, job_id):
        company = row["company"]
        if isinstance(company, dict):
            company = company.get("name", "")
        if not company:
            return None
        description = (
            row.get("description")
            or row.get("descriptionText")
            or row.get("jobDescription")
            or None
        )
        if description is not None:
            description = str(description).strip()[:8000] or None
        return Job(
            url, job_id, str(row["title"]), str(company),
            row.get("companyUrl"), row.get("companyWebsite") or row.get("companyWebsiteUrl"),
            row.get("location"), row.get("closed") if isinstance(row.get("closed"), bool) else None,
            unwrap_linkedin_apply_url(row.get("applyUrl")),
            description,
        )


class ScrapingdogProvider:
    ENDPOINT = "https://api.scrapingdog.com/linkedinjobs/"

    def __init__(self, settings):
        self.api_key = getattr(settings, "scrapingdog_key", "")

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def extract(self, url: str) -> Job:
        if not self.api_key:
            raise ProviderError("Scrapingdog credential is missing")
        job_id = linkedin_id(url)
        params = urlencode({"api_key": self.api_key, "job_id": job_id})
        request = urllib.request.Request(
            f"{self.ENDPOINT}?{params}",
            headers={"Accept": "application/json"},
        )
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=30) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"Scrapingdog returned HTTP {exc.code}") from None
        except (OSError, ValueError, urllib.error.URLError):
            raise ProviderError("Scrapingdog request failed or returned invalid JSON") from None

        row = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)
        if not isinstance(row, dict):
            raise ProviderError("Scrapingdog returned no matching job details")
        job = self.normalize(row, url, job_id)
        if not job:
            raise ProviderError("Scrapingdog returned no matching job with employer details")
        return job

    @staticmethod
    def normalize(row, url, job_id):
        title = row.get("job_position") or row.get("title")
        company = row.get("company_name") or row.get("company")
        if isinstance(company, dict):
            company = company.get("name", "")
        if not title or not company:
            return None
        description = row.get("job_description") or row.get("description") or None
        if description is not None:
            description = str(description).strip()[:8000] or None
        return Job(
            url,
            job_id,
            str(title),
            str(company),
            row.get("company_linkedin_id") or row.get("company_profile") or None,
            row.get("company_website") or None,
            row.get("job_location") or row.get("location") or None,
            None,
            unwrap_linkedin_apply_url(row.get("job_apply_link") or row.get("apply_link")),
            description,
        )


class ChainedCrawler:
    """Use Apify first, then enrich missing apply URL/description (or fall back) via Scrapingdog."""

    def __init__(self, settings, apify=None, scrapingdog=None):
        self.apify = apify or ApifyProvider(settings)
        self.scrapingdog = scrapingdog or ScrapingdogProvider(settings)

    def extract(self, url: str) -> Job:
        apify_job = None
        apify_error = None
        try:
            apify_job = self.apify.extract(url)
        except ProviderError as exc:
            apify_error = exc

        if not getattr(self.scrapingdog, "enabled", False):
            if apify_job:
                return apify_job
            raise apify_error or ProviderError("No LinkedIn crawler provider succeeded")

        # Enrich with Scrapingdog when Apify failed OR missed external_apply_url / description.
        needs_scrapingdog = (
            apify_job is None
            or not apify_job.external_apply_url
            or not apify_job.description
        )
        if not needs_scrapingdog:
            return apify_job

        try:
            dog_job = self.scrapingdog.extract(url)
        except ProviderError:
            if apify_job:
                return apify_job
            raise apify_error or ProviderError("Both Apify and Scrapingdog failed to extract job details")

        if apify_job is None:
            return dog_job

        return Job(
            linkedin_url=apify_job.linkedin_url,
            job_id=apify_job.job_id,
            title=apify_job.title or dog_job.title,
            company=apify_job.company or dog_job.company,
            company_linkedin_url=apify_job.company_linkedin_url or dog_job.company_linkedin_url,
            company_website=apify_job.company_website or dog_job.company_website,
            location=apify_job.location or dog_job.location,
            closed=apify_job.closed,
            external_apply_url=apify_job.external_apply_url or dog_job.external_apply_url,
            description=apify_job.description or dog_job.description,
        )
