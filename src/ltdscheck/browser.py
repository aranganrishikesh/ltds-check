"""Entry point for the web version, which runs this package in the browser with Pyodide."""
from __future__ import annotations

import io
import os
import tempfile
import zipfile

from .checks import run_models
from .model import LoadError, load
from .report import write


def check(path: str) -> dict:
    """Check everything under `path`, or the demo network when it is empty."""
    with tempfile.TemporaryDirectory() as tmp:
        if not path:
            from .demo import demo_zip
            path = os.path.join(tmp, "demo.zip")
            with open(path, "wb") as fh:
                fh.write(demo_zip())
        results = run_models(load(path))
        if not results:
            raise LoadError("No CIM network model found in these files.")
        out = os.path.join(tmp, "report")
        write(results, out, ("html", "json", "csv", "md"))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(os.listdir(out)):
                zf.write(os.path.join(out, name), name)
        with open(os.path.join(out, "ltds-check.html"), encoding="utf-8") as fh:
            page = fh.read()
    title = results[0].summary["model"] + (f" and {len(results) - 1} more" if len(results) > 1 else "")
    return {"html": page, "zip": buf.getvalue(), "title": title}
