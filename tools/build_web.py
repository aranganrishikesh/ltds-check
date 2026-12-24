"""Build the web version into a folder that any static host can serve.

    npm pack pyodide@314.0.8 && tar xzf pyodide-*.tgz
    python tools/build_web.py --pyodide package --out site
    python -m http.server -d site
"""
import argparse
import base64
import hashlib
import pathlib
import shutil
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNTIME = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pyodide", required=True, type=pathlib.Path, help="unpacked pyodide npm package")
    p.add_argument("--out", default="site", type=pathlib.Path)
    args = p.parse_args()

    shutil.copytree(ROOT / "web", args.out, dirs_exist_ok=True)
    runtime = args.out / "pyodide"
    runtime.mkdir(exist_ok=True)
    copied = [shutil.copy(args.pyodide / f, runtime) for f in RUNTIME if (args.pyodide / f).exists()]
    if len(copied) < 5:
        sys.exit(f"{args.pyodide} doesn't look like the pyodide npm package")
    with zipfile.ZipFile(args.out / "ltdscheck.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted((ROOT / "src" / "ltdscheck").glob("*.py")):
            zf.write(f, f"ltdscheck/{f.name}")

    # The page only runs scripts it knows. Let the report's own script through by its hash.
    sys.path.insert(0, str(ROOT / "src"))
    from ltdscheck.html_report import JS
    digest = base64.b64encode(hashlib.sha256(JS.encode()).digest()).decode()
    page = args.out / "index.html"
    text = page.read_text(encoding="utf-8")
    if "__REPORT_SCRIPT_HASH__" not in text:
        sys.exit("index.html has no place for the report script hash")
    page.write_text(text.replace("__REPORT_SCRIPT_HASH__", "sha256-" + digest), encoding="utf-8")
    print(f"Built {args.out}")


if __name__ == "__main__":
    main()
