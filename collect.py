"""Collect public LinkedIn job URLs with search provenance for a live benchmark."""

import argparse
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from tavily import TavilyClient

from .config import Settings
from .urls import linkedin_id

ROLES = [
    "software engineer", "AI engineer", "data analyst", "product manager",
    "UX designer", "account executive", "data scientist", "cloud engineer",
    "marketing manager", "operations manager", "security engineer", "financial analyst",
    "customer success manager", "business analyst", "recruiter", "frontend developer",
    "backend engineer", "research scientist", "technical writer", "project manager",
]
LOCATIONS = ["United States", "United Kingdom", "Canada", "Germany", "India", "Remote"]


def collect(output: Path, count: int = 100, seed: int = 42, max_queries: int = 60,
            per_query: int = 5, time_range: str | None = None):
    settings = Settings()
    if not settings.tavily_key:
        raise SystemExit("TAVILY_API_KEY is required")
    client = TavilyClient(api_key=settings.tavily_key, api_base_url="https://api.tavily.com")
    queries = [f'site:linkedin.com/jobs/view/ "{role}" "{location}"'
               for role in ROLES for location in LOCATIONS]
    random.Random(seed).shuffle(queries)
    seen = set()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Resume without duplicating already collected job IDs.
    if output.exists():
        for line in output.read_text(encoding="utf-8").splitlines():
            if line.strip():
                seen.add(linkedin_id(json.loads(line)["url"]))
    search_options = {"time_range": time_range} if time_range else {}
    with output.open("a", encoding="utf-8") as stream:
        for index, query in enumerate(queries[:max_queries], 1):
            if len(seen) >= count:
                break
            try:
                response = client.search(
                    query=query, search_depth="basic", max_results=20, **search_options
                )
            except Exception as exc:
                print(f"Query {index}: search failed ({type(exc).__name__})", flush=True)
                continue
            added = 0
            for row in response.get("results", []):
                try:
                    job_id = linkedin_id(row.get("url", ""))
                except (ValueError, TypeError):
                    continue
                if job_id in seen:
                    continue
                seen.add(job_id)
                record = {
                    "url": row["url"], "job_id": job_id, "search_title": row.get("title"),
                    "query": query, "collected_at": datetime.now(timezone.utc).isoformat(),
                }
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                stream.flush()
                added += 1
                if len(seen) >= count or added >= per_query:
                    break
            print(f"Query {index}: +{added}, total {len(seen)}/{count}", flush=True)
    print(f"Collected {len(seen)} distinct indexed job URLs in {output}", flush=True)
    return len(seen)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("product2/reports/job-pool.jsonl"))
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-queries", type=int, default=60)
    parser.add_argument("--per-query", type=int, default=5)
    parser.add_argument("--time-range", choices=["day", "week", "month", "year"], default=None)
    args = parser.parse_args()
    if args.count < 1 or args.max_queries < 1 or args.per_query < 1:
        parser.error("count, max-queries and per-query must be positive")
    collect(args.output, args.count, args.seed, args.max_queries, args.per_query, args.time_range)
