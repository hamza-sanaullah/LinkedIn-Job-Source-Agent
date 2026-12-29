"""Hugging Face Spaces (Gradio SDK) entrypoint hosting the JobNova FastAPI app."""

import importlib.util
import os
import pathlib
import socket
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


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    port = int(os.getenv("PORT", os.getenv("GRADIO_SERVER_PORT", "7860")))
    if not _port_in_use(port):
        uvicorn.run(app, host="0.0.0.0", port=port)
    else:
        print(f"Port {port} is already bound by the host runner; skipping duplicate uvicorn.run().", flush=True)
