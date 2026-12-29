"""Hugging Face Spaces (Gradio SDK) entrypoint hosting the JobNova FastAPI app."""

import importlib.util
import os
import pathlib
import sys

import gradio as gr
import uvicorn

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

from product2.api import app as fastapi_app  # noqa: E402

with gr.Blocks(title="JobNova Status") as demo:
    gr.Markdown("JobNova LinkedIn Job Source Agent is running at `/`")

app = gr.mount_gradio_app(fastapi_app, demo, path="/gradio")

if __name__ == "__main__":
    port = int(os.getenv("PORT", "7860"))
    uvicorn.run(app, host="0.0.0.0", port=port)
