"""Shared domain models and safe provider error types."""

from dataclasses import asdict, dataclass


class ProviderError(Exception):
    """Safe error message suitable for API responses."""


@dataclass
class Job:
    linkedin_url: str
    job_id: str
    title: str
    company: str
    company_linkedin_url: str | None
    company_website: str | None
    location: str | None
    closed: bool | None
    external_apply_url: str | None
    description: str | None = None

    def to_dict(self):
        return asdict(self)
