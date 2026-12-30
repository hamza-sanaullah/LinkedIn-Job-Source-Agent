"""Vercel Python serverless entrypoint for the JobNova FastAPI app."""

import importlib.util
import pathlib
import sys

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

from product2.api import app  # noqa: E402, F401
