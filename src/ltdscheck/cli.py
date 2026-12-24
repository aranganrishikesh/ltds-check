"""Command line: ltds-check PATH [PATH ...] [-o OUTDIR]"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import tempfile

from . import __version__
from .checks import run_models
from .model import LoadError, load
from .report import FORMATS, SEV_LABEL, write


def _formats(text: str) -> tuple[str, ...]:
    chosen = tuple(x.strip().lower() for x in text.split(",") if x.strip())
    unknown = [x for x in chosen if x not in FORMATS]
    if unknown or not chosen:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(FORMATS)}")
    return chosen


def _expand(paths: list[str]) -> list[str]:
    """Expand * and ? ourselves: the Windows command prompt passes them through as typed."""
    out = []
    for p in paths:
        out += (sorted(glob.glob(p)) or [p]) if not os.path.exists(p) and glob.has_magic(p) else [p]
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ltds-check",
                                description="Engineering checks on GB LTDS CIM network models (zip, folder or XML files).")
    p.add_argument("paths", nargs="*", help="LTDS CIM .zip files, folders or .xml files")
    p.add_argument("-o", "--out", default="ltds-check-report", help="output folder (default: ltds-check-report)")
    p.add_argument("--format", type=_formats, default=("html", "json", "csv"), metavar="LIST",
                   help="comma-separated: html, json, csv, md (default: html,json,csv)")
    p.add_argument("--existing-only", action="store_true", help="skip future-year models")
    p.add_argument("--fail-on", choices=["error", "warning", "never"], default="never",
                   help="exit with status 1 if any finding is at least this severe (for CI)")
    p.add_argument("--demo", action="store_true", help="run on a small invented network, to see what a report looks like")
    p.add_argument("--version", action="version", version=f"ltds-check {__version__}")
    args = p.parse_args(argv)
    if not args.paths and not args.demo:
        p.error("give at least one LTDS CIM file or folder, or use --demo")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # old Windows code pages can't print every name

    try:
        if args.demo:
            from .demo import demo_zip
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "demo.zip")
                with open(path, "wb") as fh:
                    fh.write(demo_zip())
                models = load(path, *_expand(args.paths))
        else:
            models = load(*_expand(args.paths))
    except (LoadError, OSError) as exc:
        print(f"ltds-check: {exc}", file=sys.stderr)
        return 2
    if args.existing_only:
        models = [m for m in models if m.kind == "existing"]
    if not models:
        print("ltds-check: no CIM models found.", file=sys.stderr)
        return 2
    results = run_models(models)
    worst = set()
    for r in results:
        s = r.summary
        print(f"\n{s['model']}  ({', '.join(s['profiles'])})")
        print(f"  {s['nodes']:,} nodes, {s['line_sections']:,} line sections, {s['transformers']:,} transformers, {s['breakers']:,} breakers")
        for f in r.findings:
            worst.add(f.severity)
            print(f"  [{SEV_LABEL[f.severity]:5}] {f.code:8} {f.title} ({f.count:,})")
        if r.changes:
            added, removed = (sum(map(len, g.values())) for g in (r.changes.added, r.changes.removed))
            print(f"  Since {r.changes.against}: {added:,} items added, {removed:,} removed, {len(r.changes.ratings):,} re-rated")
    try:
        files = write(results, args.out, args.format)
    except OSError as exc:
        print(f"ltds-check: can't write the report: {exc}", file=sys.stderr)
        return 2
    print("\nWrote:\n" + "\n".join(f"  {f}" for f in files))
    if args.fail_on == "error" and "error" in worst or args.fail_on == "warning" and worst & {"error", "warning"}:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
