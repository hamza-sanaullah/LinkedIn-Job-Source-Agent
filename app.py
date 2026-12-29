"""Hugging Face Spaces (Gradio SDK) entrypoint for JobNova LinkedIn Job Source Agent."""

import importlib.util
import json
import pathlib
import sys

import gradio as gr

try:
    import spaces
except ImportError:
    class _NoSpaces:
        @staticmethod
        def GPU(fn=None, *args, **kwargs):
            return fn if fn is not None else (lambda f: f)
    spaces = _NoSpaces()

# Ensure this folder is importable as the `product2` package.
ROOT = pathlib.Path(__file__).resolve().parent
if "product2" not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        "product2",
        ROOT / "__init__.py",
        submodule_search_locations=[str(ROOT)],
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["product2"] = mod
    spec.loader.exec_module(mod)

from product2.agent import SourceAgent  # noqa: E402
from product2.api import benchmark_summary  # noqa: E402
from product2.config import Settings  # noqa: E402


@spaces.GPU(duration=60)
def run_lookup(linkedin_url: str):
    url = (linkedin_url or "").strip()
    if not url:
        return "Please paste a LinkedIn job URL.", "", "", "{}"
    result = SourceAgent(Settings()).run(url)
    job = result.get("job") or {}
    stats = result.get("stats") or {}

    status = result.get("status", "unknown")
    board = result.get("company_jobs_list_url") or "Not found"
    job_url = result.get("job_application_url") or "Not found on board"
    match_status = result.get("job_match_status") or "not_found_on_board"
    title_pct = f"{result['title_match_pct']}%" if result.get("title_match_pct") is not None else "—"
    desc_pct = f"{result['description_match_pct']}%" if result.get("description_match_pct") is not None else "—"

    summary_md = "\n".join([
        f"### Status: `{status.upper()}`  |  Confidence: `{result.get('confidence', 'low')}`",
        f"- **Company:** {job.get('company') or '—'}",
        f"- **Job title:** {job.get('title') or '—'}",
        f"- **Location:** {job.get('location') or '—'}",
        f"- **Posting status:** {'Closed on LinkedIn' if job.get('closed') is True else 'Open on LinkedIn' if job.get('closed') is False else 'Unknown'}",
        f"- **Official website:** {result.get('official_company_website') or 'Not verified'}",
        f"- **Company jobs board:** {board}",
        f"- **Actual job posting:** {job_url} (`{match_status}` · title {title_pct} · desc {desc_pct})",
        f"- **Stats:** pages `{stats.get('pages_fetched', 0)}/{stats.get('page_limit', 13)}` · queue pops `{stats.get('queue_steps', 0)}/{stats.get('queue_step_limit', 24)}` · SB renders `{stats.get('scrapingbee_renders', 0)}` · TV extracts `{stats.get('tavily_extractions', 0)}`",
        f"- **Reason:** {result.get('reason') or '—'}",
    ])

    apify_md = json.dumps(job, indent=2, ensure_ascii=False) if job else "{}"

    lines = []
    for a in result.get("attempts") or []:
        parts = [a.get("stage", ""), a.get("outcome", ""), a.get("detail") or "", a.get("url") or ""]
        lines.append(" · ".join(p for p in parts if p))
    activity_md = "\n".join(lines) or "No attempts recorded."

    return summary_md, apify_md, activity_md, json.dumps(result, indent=2, ensure_ascii=False)


def build_benchmark_outputs():
    data = benchmark_summary()
    s = data.get("summary") or {}
    if not data.get("available"):
        return "No benchmark file found.", []
    kpi = (
        f"### Benchmark File: `{data.get('file')}`\n"
        f"- **Total distinct companies tested:** **{s.get('total', 0)}**\n"
        f"- **Found (verified boards):** **{s.get('found', 0)} / {s.get('total', 0)} ({s.get('success_rate_pct', 0)}%)**\n"
        f"- **Open postings in pool:** **{s.get('open_jobs', 0)} / {s.get('total', 0)}**\n"
        f"- **Not found / Closed / Errors:** **{s.get('not_found', 0)} / {s.get('closed', 0)} / {s.get('crawler_error', 0)}**"
    )
    table_rows = [
        [
            idx + 1,
            r.get("company") or "Unknown",
            r.get("title") or "—",
            r.get("input_url") or "—",
            r.get("status") or "—",
            r.get("board_url") or "—",
            r.get("reason") or r.get("failure_category") or "—",
        ]
        for idx, r in enumerate(data.get("rows") or [])
    ]
    return kpi, table_rows


with gr.Blocks(title="JobNova | LinkedIn Job Source Agent") as demo:
    gr.Markdown(
        "# JobNova — LinkedIn Job Source Agent\n"
        "Find an employer's verified jobs list page (and matching posting) from a LinkedIn job URL."
    )
    with gr.Tabs():
        with gr.Tab("Single lookup"):
            url_input = gr.Textbox(
                label="LinkedIn job URL",
                placeholder="https://www.linkedin.com/jobs/view/...",
            )
            submit_btn = gr.Button("Find jobs page", variant="primary")
            summary_out = gr.Markdown(label="Result summary")
            with gr.Accordion("Apify extracted data", open=False):
                apify_out = gr.Code(language="json")
            with gr.Accordion("Activity log", open=False):
                activity_out = gr.Textbox(lines=12, interactive=False, show_label=False)
            with gr.Accordion("Full JSON", open=False):
                json_out = gr.Code(language="json")

            submit_btn.click(
                fn=run_lookup,
                inputs=[url_input],
                outputs=[summary_out, apify_out, activity_out, json_out],
            )

        with gr.Tab("Benchmark (20 URLs)"):
            kpi_text, bench_rows = build_benchmark_outputs()
            gr.Markdown(kpi_text)
            gr.Dataframe(
                headers=["#", "Company", "Role", "LinkedIn URL", "Status", "Verified Jobs Board", "Notes"],
                value=bench_rows,
                interactive=False,
                wrap=True,
            )

if __name__ == "__main__":
    demo.launch(ssr_mode=False)
