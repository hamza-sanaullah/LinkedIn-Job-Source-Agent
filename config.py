import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
# Process environment takes precedence, followed by local, product2, and parent .env files.
load_dotenv(HERE / ".env", override=False)
load_dotenv(ROOT / "product2" / ".env", override=False)
load_dotenv(ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    apify_token: str = field(default_factory=lambda: os.getenv("APIFY_API_TOKEN", ""), repr=False)
    apify_actor: str = field(default_factory=lambda: os.getenv("APIFY_ACTOR_ID", "automly~linkedin-job-details-scraper"))
    tavily_key: str = field(default_factory=lambda: os.getenv("TAVILY_API_KEY", ""), repr=False)
    scrapingbee_key: str = field(
        default_factory=lambda: os.getenv("SCRAPING_BEE") or os.getenv("SCRAPINGBEE_API_KEY", ""),
        repr=False,
    )
    scrapingdog_key: str = field(default_factory=lambda: os.getenv("SCRAPINGDOG_API_KEY", ""), repr=False)
    kimi_key: str = field(default_factory=lambda: os.getenv("KIMI_API_KEY", ""), repr=False)
    kimi_base: str = field(default_factory=lambda: os.getenv("KIMI_BASE_URL", "").rstrip("/"))
    kimi_model: str = field(default_factory=lambda: os.getenv("KIMI_MODEL", "kimi-k3.1-pro"))
    kimi_enabled: bool = field(default_factory=lambda: os.getenv(
        "PRODUCT2_USE_KIMI",
        "true" if os.getenv("KIMI_API_KEY") and os.getenv("KIMI_BASE_URL") else "false",
    ).lower() == "true")
