"""Command line: ltds-check PATH [PATH ...] [-o OUTDIR]"""
from __future__ import annotations

import argparse
import sys

from . import __version__
from .checks import run_all
from .model import load
from .report import SEV_LABEL, write


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ltds-check",
                                description="Engineering checks on GB LTDS CIM network models (zip, folder or XML files).")
    p.add_argument("paths", nargs="+", help="LTDS CIM .zip files, folders or .xml files")
    p.add_argument("-o", "--out", default="ltds-check-report", help="output folder (default: ltds-check-report)")
    p.add_argument("--format", default="html,json,csv", help="comma-separated: html, json, csv")
    p.add_argument("--existing-only", action="store_true", help="skip future-year models")
    p.add_argument("--fail-on", choices=["error", "warning", "never"], default="never",
                   help="exit with status 1 if any finding is at least this severe (for CI)")
    p.add_argument("--version", action="version", version=f"ltds-check {__version__}")
    args = p.parse_args(argv)

    models = load(*args.paths)
    if args.existing_only:
        models = [m for m in models if m.kind == "existing"]
    if not models:
        print("No CIM models found.", file=sys.stderr)
        return 2
    results = [run_all(m) for m in models]
    worst = set()
    for s, findings, _duty, _headroom in results:
        print(f"\n{s['model']}  ({', '.join(s['profiles'])})")
        print(f"  {s['nodes']:,} nodes, {s['line_sections']:,} line sections, {s['transformers']:,} transformers, {s['breakers']:,} breakers")
        for f in findings:
            worst.add(f.severity)
            print(f"  [{SEV_LABEL[f.severity]:5}] {f.code:8} {f.title} ({f.count:,})")
    files = write(results, args.out, tuple(x.strip() for x in args.format.split(",")))
    print("\nWrote " + ", ".join(files))
    if args.fail_on == "error" and "error" in worst or args.fail_on == "warning" and worst & {"error", "warning"}:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
