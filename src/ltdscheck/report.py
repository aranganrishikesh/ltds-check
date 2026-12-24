"""Write results as JSON, CSV, Markdown and a single self-contained HTML page."""
from __future__ import annotations

import csv
import dataclasses
import json
import os

from . import __version__
from .checks import DUTY_ATTENTION, Result, side_by_side
from .html_report import to_html

SEV_LABEL = {"error": "Error", "warning": "Check", "info": "Info"}
FORMATS = ("html", "json", "csv", "md")


def _round(v, digits=3):
    return None if v is None else round(v, digits)


def _duty_dict(r):
    return {"substation": r.substation, "breaker": r.breaker, "node": r.node, "kV": r.kv, "fault": r.fault,
            "quantity": r.quantity, "duty_kA": r.duty_ka, "rating_kA": r.rating_ka,
            "utilisation": round(r.utilisation, 4), "rating_suspect": r.rating_suspect}


def _head_dict(r):
    return {"demand_group": r.demand_group, "season": r.season, "firm_MVA": r.firm_mva,
            "max_load_MVA": r.max_load_mva, "headroom_MVA": round(r.headroom_mva, 3), "forecast_date": r.forecast_date,
            "forecast_load_MVA": r.forecast_load_mva, "forecast_headroom_MVA": _round(r.forecast_headroom_mva)}


def _tx_dict(r):
    return {"transformer": r.transformer, "substation": r.substation, "windings": r.windings, "hv_kV": r.hv_kv, "lv_kV": r.lv_kv,
            "ratedS_MVA": r.rated_s_mva, "limit_MVA": _round(r.limit_mva), "limit_max_MVA": _round(r.limit_max_mva),
            "z_percent": _round(r.z_percent, 2), "z_base_MVA": _round(r.limit_mva or r.rated_s_mva)}


def _fault_dict(r):
    return {"substation": r.substation, "node": r.node, "kV": r.kv, "busbar": r.busbar, "three_phase_kA": r.three_phase_ka,
            "three_phase_MVA": _round(r.three_phase_mva, 1), "peak_kA": r.peak_ka, "single_phase_kA": r.single_phase_ka,
            "x_over_r": _round(r.x_over_r, 2)}


def _line_dict(r):
    return {"line": r.line, "from": r.from_end, "to": r.to_end, "kV": r.kv, "length_km": r.length_km,
            "r_ohm": r.r_ohm, "x_ohm": r.x_ohm, "spring_A": _round(r.spring_a, 1), "summer_A": _round(r.summer_a, 1),
            "autumn_A": _round(r.autumn_a, 1), "winter_A": _round(r.winter_a, 1), "lowest_A": _round(r.lowest_a, 1),
            "lowest_MVA": _round(r.lowest_mva, 1)}


TABLES = (("switchgear-duty", "duty", _duty_dict), ("demand-headroom", "headroom", _head_dict),
          ("transformers", "transformers", _tx_dict), ("lines", "lines", _line_dict), ("fault-levels", "faults", _fault_dict))


def to_json(results: list[Result]) -> dict:
    names, measures = side_by_side(results)
    return {"tool": "ltds-check", "version": __version__,
            "side_by_side": [{"measure": what, "share": share, **dict(zip(names, values, strict=True))} for what, values, share in measures],
            "models": [{"summary": r.summary, "findings": [dataclasses.asdict(f) for f in r.findings],
                        **{name.replace("-", "_"): [conv(x) for x in getattr(r, attr)]
                           for name, attr, conv in TABLES},
                        "usability": [dataclasses.asdict(u) for u in r.usability],
                        "changes": dataclasses.asdict(r.changes) if r.changes else None}
                       for r in results]}


def show(value: float | None, share: bool) -> str:
    """A side-by-side value as text. Nothing short of all of them reads as 100%."""
    if value is None:
        return ""
    if not share:
        return f"{value:,.0f}"
    return "100%" if value >= 1 else f"{min(100 * value, 99.9):.1f}%"


def to_markdown(results: list[Result]) -> str:
    """A short summary, for issues, pull requests and CI job summaries."""
    def cell(x) -> str:
        return str(x).replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")
    out = ["# ltds-check summary", ""]
    names, measures = side_by_side(results)
    if names:
        out += ["## Areas side by side", "", "| | " + " | ".join(map(cell, names)) + " |", "| --- |" + " ---: |" * len(names)]
        out += [f"| {cell(what)} | " + " | ".join(show(v, share) for v in values) + " |" for what, values, share in measures]
        out.append("")
    for r in results:
        s = r.summary
        out += [f"## {cell(s['model'])}", "",
                f"{s['nodes']:,} nodes, {s['line_sections']:,} line sections, {s['transformers']:,} transformers, {s['breakers']:,} breakers", "",
                "| Code | Level | Finding | Count |", "| --- | --- | --- | ---: |"]
        out += [f"| {f.code} | {SEV_LABEL[f.severity]} | {cell(f.title)} | {f.count:,} |" for f in r.findings]
        if r.usability:
            out += ["", "| Published values | Usable | Of |", "| --- | ---: | ---: |"]
            out += [f"| {u.what} | {u.usable:,} | {u.total:,} |" for u in r.usability]
        if r.changes and r.changes.ratings:
            out += ["", f"| Rating changes from {cell(r.changes.against)} | Now | Future |", "| --- | ---: | ---: |"]
            out += [f"| {cell(x['name'])} | {x['now']:g} {x['unit']} | {x['future']:g} {x['unit']} |" for x in r.changes.ratings[:20]]
        out.append("")
    out.append(f"ltds-check {__version__}. Findings are questions to ask the network operator, not conclusions.")
    return "\n".join(out) + "\n"


def _csv_safe(v):
    """Names come from downloaded files: stop a spreadsheet from running one as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def write(results: list[Result], outdir: str, formats=("html", "json", "csv")) -> list[str]:
    os.makedirs(outdir, exist_ok=True)
    written = []

    def save(name: str, text: str) -> None:
        p = os.path.join(outdir, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        written.append(p)

    if "html" in formats:
        save("ltds-check.html", to_html(results))
    if "json" in formats:
        save("ltds-check.json", json.dumps(to_json(results), indent=1))
    if "md" in formats:
        save("ltds-check.md", to_markdown(results))
    if "csv" in formats:
        names, measures = side_by_side(results)
        if names:
            p = os.path.join(outdir, "areas-side-by-side.csv")
            with open(p, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(["measure", *map(_csv_safe, names)])
                w.writerows([what, *(_round(v, 4) for v in values)] for what, values, _share in measures)
            written.append(p)
        used: set[str] = set()
        for r in results:
            tag = base = _slug(r.summary["model"])
            n = 2
            while tag in used:
                tag, n = f"{base}-{n}", n + 1
            used.add(tag)
            tables = [(name, [conv(x) for x in getattr(r, attr)]) for name, attr, conv in TABLES]
            for name, rows in [*tables, ("rating-changes", r.changes.ratings if r.changes else [])]:
                if not rows:
                    continue
                p = os.path.join(outdir, f"{tag}-{name}.csv")
                with open(p, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel then reads names correctly
                    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                    w.writeheader()
                    w.writerows({k: _csv_safe(v) for k, v in row.items()} for row in rows)
                written.append(p)
    return written


def _slug(text: str) -> str:
    out = "".join(c if c.isascii() and c.isalnum() else "-" for c in text.lower()).strip("-")
    while "--" in out:
        out = out.replace("--", "-")
    return out


__all__ = ["DUTY_ATTENTION", "FORMATS", "SEV_LABEL", "to_html", "to_json", "to_markdown", "write"]
