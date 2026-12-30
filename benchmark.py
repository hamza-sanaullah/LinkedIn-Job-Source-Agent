"""Run a resumable, bounded live benchmark against collected LinkedIn URLs."""

import utils.session
import argparse
import csv
import hashlib
import json
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path

from .agent import SourceAgent
from .config import Settings
from .crawler import ApifyProvider
from .models import Job, ProviderError
from .urls import linkedin_id


def now():
    return datetime.now(timezone.utc).isoformat()


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip()]


def code_fingerprint():
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for path in sorted(root.glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


class CachedCrawler:
    def __init__(self, job, error=None):
        self.job = job
        self.error = error

    def extract(self, url):
        if self.error:
            raise ProviderError(self.error)
        if not self.job:
            raise ProviderError("Apify returned no matching job with employer details")
        return self.job


def extract_batch(items):
    try:
        jobs = ApifyProvider(Settings()).extract_many([item["url"] for item in items])
        return jobs, None
    except ProviderError as exc:
        return {}, str(exc)
    except Exception as exc:
        return {}, f"Apify batch failed ({type(exc).__name__})"


def run_case(item, job, error=None, crawl_checked_at=None):
    start = time.monotonic()
    try:
        result = SourceAgent(Settings(), crawler=CachedCrawler(job, error)).run(item["url"])
    except Exception as exc:
        # Never include exception messages from providers, which may contain credentials.
        result = {"status": "internal_error", "warnings": [type(exc).__name__],
                  "company_jobs_list_url": None, "evidence": []}
    success = result.get("status") == "found" and bool(result.get("company_jobs_list_url"))
    return {
        "input_url": item["url"], "job_id": linkedin_id(item["url"]),
        "search_title": item.get("search_title"), "collection_query": item.get("query"),
        "checked_at": now(), "duration_seconds": round(time.monotonic() - start, 2),
        "crawl_checked_at": crawl_checked_at or now(),
        "success": success, "failure_category": None if success else (
            result.get("failure_category") or
            ("navigation_blocked" if any(
                a.get("outcome") == "failed" and a.get("stage") in {"page", "extract"}
                for a in result.get("attempts", [])
            ) and result.get("status") == "not_found" else result.get("status"))
        ),
        "result": result,
    }


def report(rows, output):
    statuses = Counter(row["result"].get("status", "unknown") for row in rows)
    failures = Counter(row["failure_category"] for row in rows if not row["success"])
    successes = sum(row["success"] for row in rows)
    total = len(rows)
    lines = [
        "# LinkedIn Job Source Agent benchmark", "",
        f"Report generated {now()}.", "",
        f"Processed **{total}** URLs. Found **{successes}/{total}** "
        f"({successes / total:.1%}) verified-by-agent boards." if total else "No cases processed.",
        "", "## Outcomes", "",
        "| Status | Count |", "| --- | ---: |",
        *[f"| {status} | {count} |" for status, count in sorted(statuses.items())],
        "", "## Failure categories", "",
        "| Category | Count |", "| --- | ---: |",
        *[f"| {category} | {count} |" for category, count in sorted(failures.items())],
        "", "## Successful examples", "",
    ]
    for row in [r for r in rows if r["success"]][:8]:
        job = row["result"].get("job") or {}
        lines.append(f"- [{job.get('company', 'Employer')}]({row['result']['company_jobs_list_url']})"
                     f" from [LinkedIn]({row['input_url']}).")
    lines += ["", "## Failed examples", ""]
    for row in [r for r in rows if not r["success"]][:12]:
        result = row["result"]
        reason = result.get("reason") or "; ".join(result.get("warnings", [])) or row["failure_category"]
        lines.append(f"- [{row['job_id']}]({row['input_url']}): {row['failure_category']} — {reason}")
    lines += [
        "", "## Interpretation", "",
        "URLs were selected from indexed LinkedIn search results, deduplicated by job ID. "
        "This is a search-derived sample, not a random sample of all LinkedIn jobs. "
        "The denominator includes closed postings and provider failures. "
        "Success means the agent returned a board with verification evidence. "
        "Heuristic verification can be wrong and requires manual review.", "",
        f"Full evidence and diagnostics are in [{output.name}]({output.name}).", "",
    ]
    output.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    with output.with_suffix(".csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=[
            "input_url", "checked_at", "success", "status", "company", "board_url",
            "closed", "failure_category", "reason", "duration_seconds",
        ])
        writer.writeheader()
        for row in rows:
            result = row["result"]
            job = result.get("job") or {}
            writer.writerow({
                "input_url": row["input_url"], "checked_at": row["checked_at"],
                "success": row["success"], "status": result.get("status"),
                "company": job.get("company"), "board_url": result.get("company_jobs_list_url"),
                "closed": job.get("closed"), "failure_category": row["failure_category"],
                "reason": result.get("reason") or "; ".join(result.get("warnings", [])),
                "duration_seconds": row["duration_seconds"],
            })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("product2/reports/job-pool.jsonl"))
    parser.add_argument("--output", type=Path, required=True, help="Output JSONL path")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--crawler-workers", type=int, default=2)
    parser.add_argument("--reuse-crawl", type=Path, action="append", default=[],
                        help="Reuse recorded Apify job data from an earlier benchmark")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if not 1 <= args.workers <= 16:
        parser.error("workers must be between 1 and 16")
    if not 1 <= args.batch_size <= 20 or not 1 <= args.crawler_workers <= 4:
        parser.error("batch-size must be 1 to 20 and crawler-workers must be 1 to 4")
    items = read_jsonl(args.input)
    unique = {linkedin_id(item["url"]): item for item in items}
    items = list(unique.values())[:args.limit]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    metadata = args.output.with_suffix(".run.json")
    fingerprint = code_fingerprint()
    if metadata.exists():
        previous = json.loads(metadata.read_text(encoding="utf-8"))
        if previous["code_sha256"] != fingerprint:
            parser.error("Code changed since this run. Choose a new output path.")
    else:
        metadata.write_text(json.dumps({
            "started_at": now(), "code_sha256": fingerprint, "workers": args.workers,
            "input": str(args.input), "requested": len(items),
            "reuse_crawl": [str(path) for path in args.reuse_crawl],
        }, indent=2), encoding="utf-8")
    rows = read_jsonl(args.output) if args.output.exists() else []
    done = {row["job_id"] for row in rows}
    remaining = [item for item in items if linkedin_id(item["url"]) not in done]
    cached = {}
    for path in args.reuse_crawl:
        for row in read_jsonl(path):
            job = row.get("result", {}).get("job")
            if job:
                cached[row["job_id"]] = (Job(**job), row.get("crawl_checked_at") or row["checked_at"])
    with (args.output.open("a", encoding="utf-8") as stream,
          ThreadPoolExecutor(max_workers=args.crawler_workers) as crawlers,
          ThreadPoolExecutor(max_workers=args.workers) as workers):
        fresh = [item for item in remaining if linkedin_id(item["url"]) not in cached]
        batches = [fresh[i:i + args.batch_size] for i in range(0, len(fresh), args.batch_size)]
        pending = {crawlers.submit(extract_batch, batch): ("batch", batch) for batch in batches}
        for item in remaining:
            job_id = linkedin_id(item["url"])
            if job_id in cached:
                job, checked_at = cached[job_id]
                pending[workers.submit(run_case, item, job, None, checked_at)] = ("case", item)
        while pending:
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in completed:
                kind, payload = pending.pop(future)
                if kind == "batch":
                    jobs, error = future.result()
                    for item in payload:
                        job = jobs.get(linkedin_id(item["url"]))
                        task = workers.submit(run_case, item, job, error)
                        pending[task] = ("case", item)
                    continue
                row = future.result()
                rows.append(row)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print(f"{len(rows)}/{len(items)} {row['result']['status']} "
                      f"{row['duration_seconds']}s", flush=True)
    report(rows, args.output)
    print(f"Report: {args.output.with_suffix('.md')}", flush=True)


if __name__ == "__main__":
    main()
