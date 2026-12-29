"""Summarize saved benchmark files without making network requests."""

import csv
import json
from collections import Counter
from pathlib import Path

REPORTS = Path(__file__).resolve().parent / "reports"
STAGES = [
    ("v1", "benchmark-v1-partial.jsonl"),
    ("v2", "benchmark-v2-partial.jsonl"),
    ("v3", "benchmark-100.jsonl"),
    ("scope-hardened", "benchmark-safe-100.jsonl"),
]


def read_rows(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def main():
    pool = read_rows(REPORTS / "job-pool-diverse.jsonl")
    latest = {}
    stage_counts = []
    for stage, filename in STAGES:
        rows = read_rows(REPORTS / filename)
        counts = Counter(row["result"].get("status", "unknown") for row in rows)
        stage_counts.append((stage, len(rows), counts))
        for row in rows:
            latest[row["job_id"]] = (stage, row)

    lines = [
        "# Job source benchmark — partial report", "",
        f"Collected **{len(pool)}** distinct indexed LinkedIn URLs. "
        f"Recorded outcomes for **{len(latest)}** distinct IDs across revisions.", "",
        "The 100-case run did not complete. Automatic approval review blocked further "
        "network execution after flagging a possible unsolicited Braintrust telemetry "
        "endpoint with an unverifiable payload. No telemetry payload was verified. "
        "Do not interpret the partial runs as a 100-URL success rate.", "",
        "## Recorded runs", "",
        "| Revision | Cases | Found | Closed | Not found | Ambiguous | Crawler errors |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for stage, count, counts in stage_counts:
        lines.append(f"| {stage} | {count} | {counts['found']} | {counts['closed']} | "
                     f"{counts['not_found']} | {counts['ambiguous']} | {counts['crawler_error']} |")
    lines += [
        "", "Runs overlap and use different discovery revisions. They must not be added "
        "together or compared as independent samples. Reused crawler records are marked "
        "with their original check time in later runs.", "",
        "## Observed behavior", "",
        "- The agent found candidate boards for Grafana Labs, Energy Exemplar, Twine, "
        "Curate Partners and RecruiterForge in v3. These are agent-verified results "
        "and still need independent manual review.",
        "- Many indexed postings were marked closed by Apify. A closed posting can "
        "still lead to a valid employer board when independent evidence is available.",
        "- Some crawler responses contained no matching job data. Navigation failures "
        "and multiple candidate boards also occurred.",
        "- Regional and query-filtered career URLs can look like different boards. "
        "The current code deduplicates query variants of the same path. Regional "
        "paths remain distinct for review.",
        "- The current code records discovery attempts, searches supported ATS hosts, "
        "checks embedded board URLs and limits redundant page inspections.",
        "- Credential-bearing requests are restricted to the configured Apify, Tavily "
        "and Alibaba Model Studio hosts. Braintrust destinations are blocked.",
        "", "## Sample limitations", "",
        "The pool was collected through indexed web searches across role/location "
        "queries. It is not a random sample of all LinkedIn jobs. Search indexing "
        "favours older postings. Multiple postings may belong to the same employer. "
        "The 36-case run predates the final scope and diagnostic changes.",
        "", "## Case data", "",
        "[Case-by-case CSV](benchmark-cases.csv) includes all 100 input URLs, the "
        "latest recorded revision, returned URL, status and reason. Unprocessed "
        "cases are explicitly marked. Raw JSONL files retain the evidence trails.", "",
        "## Completion", "",
        "The remaining cases require authorized live provider and target-site access. "
        "Run the benchmark only after the outbound request and telemetry scope has "
        "been reviewed and approved. A new output path is required for a changed code revision.",
    ]
    (REPORTS / "benchmark-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    fields = ["job_id", "input_url", "revision", "checked_at", "company", "job_closed",
              "status", "board_url", "failure_category", "reason", "evidence_count"]
    with (REPORTS / "benchmark-cases.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for item in pool:
            stage, row = latest.get(item["job_id"], (None, {}))
            result = row.get("result", {})
            job = result.get("job") or {}
            writer.writerow({
                "job_id": item["job_id"], "input_url": item["url"], "revision": stage,
                "checked_at": row.get("checked_at"), "company": job.get("company"),
                "job_closed": job.get("closed"), "status": result.get("status", "unprocessed"),
                "board_url": result.get("company_jobs_list_url"),
                "failure_category": row.get("failure_category"), "reason": result.get("reason")
                or "; ".join(result.get("warnings", [])), "evidence_count": len(result.get("evidence", [])),
            })
    print(f"Wrote partial report for {len(latest)} of {len(pool)} distinct IDs.")


if __name__ == "__main__":
    main()
