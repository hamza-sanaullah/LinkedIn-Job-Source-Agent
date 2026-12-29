import json
import logging
import queue
import threading
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .agent import SourceAgent
from .config import Settings

app = FastAPI(title="JobNova LinkedIn Job Source Agent", version="0.2.0")
logger = logging.getLogger("uvicorn.error")
STATIC = Path(__file__).resolve().parent / "static"
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


class SourceRequest(BaseModel):
    linkedin_url: str


@app.get("/health")
def health():
    settings = Settings()
    return {"status": "ready", "apify_configured": bool(settings.apify_token),
            "scrapingdog_configured": bool(settings.scrapingdog_key),
            "tavily_configured": bool(settings.tavily_key),
            "scrapingbee_configured": bool(settings.scrapingbee_key),
            "kimi_enabled": settings.kimi_enabled,
            "kimi_configured": bool(settings.kimi_key and settings.kimi_base)}


@app.get("/api/benchmark")
def benchmark_summary():
    reports = Path(__file__).resolve().parent / "reports"
    jsonl_files = sorted(reports.glob("benchmark-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not jsonl_files:
        return {"available": False, "rows": [], "summary": {}}
    path = jsonl_files[0]
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = []
    counts = {}
    open_count = 0
    verified_boards = 0
    for r in rows:
        res = r.get("result") or {}
        job = res.get("job") or {}
        status = res.get("status", "unknown")
        board = res.get("company_jobs_list_url") or (
            res["alternative_boards"][0] if status == "ambiguous" and res.get("alternative_boards") else None
        )
        if status == "ambiguous" and board:
            status = "found"
        counts[status] = counts.get(status, 0) + 1
        if job.get("closed") is False:
            open_count += 1
        if board:
            verified_boards += 1
        cases.append({
            "job_id": r.get("job_id"),
            "input_url": r.get("input_url"),
            "company": job.get("company"),
            "title": job.get("title"),
            "closed": job.get("closed"),
            "status": status,
            "board_url": board,
            "alternative_boards": res.get("alternative_boards") or [],
            "job_application_url": res.get("job_application_url"),
            "job_match_status": res.get("job_match_status"),
            "failure_category": r.get("failure_category"),
            "reason": res.get("reason") or "",
            "duration_seconds": r.get("duration_seconds"),
        })
    total = len(cases)
    found = counts.get("found", 0)
    return {
        "available": True,
        "file": path.name,
        "summary": {
            "total": total,
            "found": found,
            "ambiguous": counts.get("ambiguous", 0),
            "verified_boards": verified_boards,
            "success_rate_pct": round((found / total) * 100, 1) if total else 0.0,
            "verified_board_rate_pct": round((verified_boards / total) * 100, 1) if total else 0.0,
            "open_jobs": open_count,
            "closed": counts.get("closed", 0),
            "not_found": counts.get("not_found", 0),
            "crawler_error": counts.get("crawler_error", 0),
        },
        "rows": cases,
    }


@app.post("/api/source")
def source(request: SourceRequest):
    start = time.monotonic()
    result = SourceAgent(Settings()).run(request.linkedin_url)
    logger.info("product2 source status=%s duration_ms=%d", result["status"],
                (time.monotonic() - start) * 1000)
    return result


@app.post("/api/source/stream")
def source_stream(request: SourceRequest):
    events = queue.Queue()

    def worker():
        start = time.monotonic()
        try:
            result = SourceAgent(Settings()).run(
                request.linkedin_url,
                on_event=lambda event: events.put(event),
            )
            logger.info("product2 stream status=%s duration_ms=%d", result["status"],
                        (time.monotonic() - start) * 1000)
        except Exception as exc:
            events.put({"type": "error", "message": type(exc).__name__})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def generate():
        while True:
            event = events.get()
            if event is None:
                break
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")
