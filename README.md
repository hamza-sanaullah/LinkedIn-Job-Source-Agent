---
title: LinkedIn Job Source Agent
emoji: 🔎
colorFrom: indigo
colorTo: blue
sdk: gradio
app_file: app.py
pinned: false
---

# Product 2 — LinkedIn Job Source Agent

Find an employer's company-wide jobs page from a LinkedIn job URL. The service returns the job details, verified listing, evidence, confidence and failure warnings.

## Setup with uv

Run from the repository root with Python 3.11+ and uv installed.

```powershell
uv sync
uv run uvicorn product2.api:app --reload --port 8001
```

Open http://127.0.0.1:8001 for the frontend or http://127.0.0.1:8001/docs for the API.

Product 2 loads `product2/.env` and then the root `.env`. Existing process environment variables take precedence. Both files are excluded from Git. Configure the following values without committing them.

```dotenv
APIFY_API_TOKEN=
APIFY_ACTOR_ID=automly~linkedin-job-details-scraper
TAVILY_API_KEY=
KIMI_API_KEY=
KIMI_BASE_URL=https://YOUR_WORKSPACE.YOUR_REGION.maas.aliyuncs.com/compatible-mode/v1
KIMI_MODEL=kimi-k3.1-pro
PRODUCT2_USE_KIMI=true
```

Kimi is optional. Set `PRODUCT2_USE_KIMI=false` to disable it. Use the base URL and model ID assigned to your account. Provider calls may incur charges.

## How search works

1. The Apify adapter extracts job and employer details.
2. The Tavily Python SDK searches for the employer's careers page and role or ATS links. The adapter uses basic search with up to six results per query.
3. The optional Kimi ranker orders observed URLs. It cannot add new URLs.
4. The verifier fetches public HTTPS pages, follows redirects and checks employer and role evidence. It uses Tavily extraction for blocked or JavaScript-only ATS pages. Supported ATS patterns include Ashby, Lever and Greenhouse.
5. The API returns `found`, `not_found`, `ambiguous`, `closed`, `crawler_error` or `invalid_input` with evidence and warnings.

Search results alone do not establish verification. Checks use content and link heuristics. Closed postings can still return a verified company board with medium confidence when the board independently identifies the employer and lists roles. The job's `closed` field remains true. Tavily extraction does not expose HTTP redirect chains. Unsupported or inaccessible pages may fail. Review evidence before relying on a result.

## Demo and tests

```powershell
.\product2\demo.ps1
uv run python -m product2.cli source "https://www.linkedin.com/jobs/view/4427787182/"
uv run python -m unittest discover -s product2/tests -v
uv run ruff check product2
uv run ruff format product2
```

The Harvey demo invokes live providers. Unit tests use local fixtures only.

## Evaluation

Collect at least 20 distinct real LinkedIn job URLs in `product2/real-urls.txt`, one per line. Record the source and collection date for the demo. The runner randomly samples 20 with a reproducible seed.

```powershell
uv run python -m product2.cli evaluate product2/real-urls.txt --seed 42
```

Results are written to `product2/evaluation-results/` as timestamped JSONL and a summary. Only verified `found` results count as successes. Closed postings and provider failures remain in the denominator. No live evaluation is bundled.

## Larger benchmarks

The collector records the search query, timestamp and unique LinkedIn job ID.
The benchmark batches Apify extraction, then runs discovery for each URL.
Provider requests can incur charges. Review the outbound network scope before
running a live benchmark.

```powershell
uv run python -m product2.collect --count 100 --per-query 5 --output product2/reports/new-pool.jsonl
uv run python -m product2.benchmark --input product2/reports/new-pool.jsonl --output product2/reports/new-run.jsonl --workers 4 --crawler-workers 1
```

The runner writes JSONL, CSV, Markdown and run metadata. Use a new output
filename after code changes. The optional `--reuse-crawl` flag reuses recorded
Apify results with their original timestamps.

The existing [partial report](reports/benchmark-report.md) records the
interrupted benchmark. Automatic approval review flagged possible unsolicited
Braintrust telemetry. The code blocks Braintrust destinations and restricts
credential-bearing requests to the approved provider hosts. The remaining
live benchmark requires an approved outbound scope.
