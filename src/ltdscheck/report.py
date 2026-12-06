"""Write results as JSON, CSV and a single self-contained HTML page."""
from __future__ import annotations

import csv
import dataclasses
import html
import json
import math
import os

from . import __version__
from .checks import DUTY_ATTENTION

SEV_LABEL = {"error": "Error", "warning": "Check", "info": "Info"}


def _duty_dict(r):
    return {"substation": r.substation, "breaker": r.breaker, "node": r.node, "kV": r.kv, "fault": r.fault,
            "quantity": r.quantity, "duty_kA": r.duty_ka, "rating_kA": r.rating_ka,
            "utilisation": round(r.utilisation, 4), "rating_suspect": r.rating_suspect}


def _head_dict(r):
    return {"demand_group": r.demand_group, "season": r.season, "firm_MVA": r.firm_mva,
            "max_load_MVA": r.max_load_mva, "headroom_MVA": round(r.headroom_mva, 3)}


def to_json(results) -> dict:
    return {"tool": "ltds-check", "version": __version__,
            "models": [{"summary": s, "findings": [dataclasses.asdict(f) for f in findings],
                        "switchgear_duty": [_duty_dict(r) for r in duty],
                        "demand_headroom": [_head_dict(r) for r in headroom]}
                       for s, findings, duty, headroom in results]}


def write(results, outdir: str, formats=("html", "json", "csv")) -> list[str]:
    os.makedirs(outdir, exist_ok=True)
    written = []
    if "json" in formats:
        p = os.path.join(outdir, "ltds-check.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(to_json(results), fh, indent=1)
        written.append(p)
    if "csv" in formats:
        for s, _f, duty, headroom in results:
            tag = _slug(s["model"])
            for name, rows, conv in (("switchgear-duty", duty, _duty_dict), ("demand-headroom", headroom, _head_dict)):
                if not rows:
                    continue
                p = os.path.join(outdir, f"{tag}-{name}.csv")
                with open(p, "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(conv(rows[0]).keys()))
                    w.writeheader()
                    w.writerows(conv(x) for x in rows)
                written.append(p)
    if "html" in formats:
        p = os.path.join(outdir, "ltds-check.html")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(to_html(results))
        written.append(p)
    return written


def _slug(text: str) -> str:
    out = "".join(c if c.isalnum() else "-" for c in text.lower()).strip("-")
    while "--" in out:
        out = out.replace("--", "-")
    return out



def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _table(headers, rows) -> str:
    th = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tablewrap"><table class="sortable"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _num(v, digits=2) -> str:
    return "" if v is None else f'<span class="n">{v:,.{digits}f}</span>'


def _pct(u) -> str:
    if u is None:
        return ""
    cls = "hot" if u >= 1 else "warm" if u >= DUTY_ATTENTION else ""
    return f'<span class="n {cls}">{math.floor(u * 100)}%</span>'


def _model_html(result) -> str:
    s, findings, duty, headroom = result
    meta = (f"Profiles: {', '.join(s['profiles'])} · published {s['created'][:10]} · {s['nodes']:,} nodes · "
            f"{s['line_sections']:,} line sections · {s['transformers']:,} transformers · {s['breakers']:,} breakers")
    parts = [f"<section class=\"model\"><h2>{_e(s['model'])}</h2><p class=\"muted\">{_e(meta)}</p><h3>Findings</h3>"]
    for f in findings:
        ex = ""
        if f.examples:
            keys = list(f.examples[0].keys())
            ex = "<details><summary>Examples</summary>" + _table(keys, [[_e(e.get(k)) for k in keys] for e in f.examples]) + "</details>"
        parts.append(f'<div class="finding {f.severity}"><span class="badge">{SEV_LABEL[f.severity]}</span>'
                     f'<b>{_e(f.code)} {_e(f.title)}</b><span class="count">{f.count:,}</span><p>{_e(f.detail)}</p>{ex}</div>')
    top = [r for r in duty if r.utilisation >= 0.8][:300]
    if top:
        parts.append("<h3>Switchgear duty (80% and above)</h3>" + _table(
            ["Substation", "Breaker", "kV", "Fault", "Duty", "Duty kA", "Rating kA", "Utilisation"],
            [[_e(r.substation), _e(r.breaker), _num(r.kv, 0), _e(r.fault),
              _e(r.quantity + (" (suspect rating)" if r.rating_suspect else "")),
              _num(r.duty_ka), _num(r.rating_ka), _pct(r.utilisation)] for r in top]))
    if headroom:
        parts.append("<h3>Demand headroom</h3>" + _table(
            ["Demand group", "Season", "Firm MVA", "Max load MVA", "Headroom MVA"],
            [[_e(r.demand_group), _e(r.season), _num(r.firm_mva, 1), _num(r.max_load_mva, 1),
              f'<span class="n {"hot" if r.headroom_mva < 0 else ""}">{r.headroom_mva:,.1f}</span>'] for r in headroom]))
    parts.append("</section>")
    return "".join(parts)


CSS = """
:root{color-scheme:light dark;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--page:#fff;--err:#b42318;--chk:#b54708;--info:#175cd3;--hotbg:#fee4e2;--warmbg:#fef0c7}
@media (prefers-color-scheme:dark){:root{--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--page:#111;--err:#f97066;--chk:#fdb022;--info:#84adff;--hotbg:#55160c;--warmbg:#4e1d09}}
body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--page);max-width:1060px;margin:28px auto;padding:0 20px}
h2{margin-top:40px} .muted{color:var(--ink2)}
.finding{border-left:4px solid var(--info);padding:6px 12px;margin:10px 0} .finding.error{border-left-color:var(--err)} .finding.warning{border-left-color:var(--chk)}
.finding p{margin:4px 0} .badge{font-size:12px;font-weight:600;text-transform:uppercase;margin-right:6px} .count{float:right;color:var(--ink2)}
.tablewrap{max-height:480px;overflow:auto;border:1px solid var(--grid);margin:6px 0 16px}
table{border-collapse:collapse;width:100%;font-size:13px} th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--grid)}
th{cursor:pointer;background:var(--page);position:sticky;top:0} .n{font-variant-numeric:tabular-nums}
.n.hot{background:var(--hotbg);padding:1px 4px} .n.warm{background:var(--warmbg);padding:1px 4px}
"""

JS = """
document.querySelectorAll('table.sortable th').forEach((th,i)=>th.addEventListener('click',()=>{
 const tb=th.closest('table').tBodies[0],rows=[...tb.rows],asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
 const v=r=>{const t=r.cells[i].innerText.replace('%','').replace(/,/g,'');const n=parseFloat(t);return isNaN(n)?t.toLowerCase():n};
 rows.sort((a,b)=>{const x=v(a),y=v(b);return (x>y?1:x<y?-1:0)*(asc?1:-1)});rows.forEach(r=>tb.appendChild(r))}));
"""


def to_html(results) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ltds-check report</title><style>{CSS}</style></head><body>
<h1>ltds-check report</h1>
<p class="muted">ltds-check {__version__} · engineering checks on GB LTDS CIM network models.
These checks look for data that is missing, implausible or worth asking about, using only what the network operator
published. They are not a substitute for the operator's own studies. See
<a href="https://github.com/aranganrishikesh/ltds-check/blob/main/docs/CHECKS.md">docs/CHECKS.md</a>.</p>
{''.join(_model_html(r) for r in results)}
<script>{JS}</script>
</body></html>"""
