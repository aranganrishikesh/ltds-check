"""The HTML report: one self-contained page, no network access, light and dark."""
from __future__ import annotations

import html
import math
from collections import defaultdict

from . import __version__
from .checks import DUTY_ATTENTION, Result, side_by_side

LABEL = {"error": "Error", "warning": "Check", "info": "Info"}
CLASS_NAMES = {"Substation": "substation", "PowerTransformer": "transformer", "ACLineSegment": "line section", "Breaker": "breaker",
               "BusbarSection": "busbar section", "DemandGroup": "demand group", "BusbarGroup": "busbar group"}
FAULT_NAMES = {"threePhase": "3-phase", "singlePhase": "1-phase"}
MAX_ROWS = 3000   # per table; the CSV files always hold everything
TOP = 15
W = 640           # chart width in SVG units


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _pct(u: float) -> str:
    """Rounds down, so 99.6% never reads as 100%."""
    return f"{math.floor(u * 100 + 1e-9)}%"


def _n(v, digits=1) -> str:
    return "" if v is None else f"{v:,.{digits}f}"


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _plural(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


# ---------------------------------------------------------------- charts

def _ticks(top: float) -> list[float]:
    step = next(s for s in (0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000) if top / s <= 7)
    return [i * step for i in range(int(top / step + 1e-9) + 1)]


def _svg(height: float, label: str, body: str) -> str:
    return f'<svg viewBox="0 0 {W} {height:g}" role="img" aria-label="{_e(label)}">{body}</svg>'


def _axis(x, ticks, top, bottom, fmt) -> str:
    return "".join(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top}" y2="{bottom}"/>'
                   f'<text class="tick" x="{x(t):.1f}" y="{bottom + 16}" text-anchor="middle">{fmt(t)}</text>' for t in ticks)


def _limit_line(x, at, top, bottom, text) -> str:
    return (f'<line class="limit" x1="{x(at):.1f}" x2="{x(at):.1f}" y1="{top - 4}" y2="{bottom}"/>'
            f'<text class="tick strong" x="{x(at):.1f}" y="{top - 9}" text-anchor="middle">{_e(text)}</text>')


def _bars(rows: list[tuple[str, float, str]], label: str) -> str:
    """Horizontal bars of utilisation: (name, value, tooltip)."""
    left, right, top, step = 214, 46, 24, 24
    bottom = top + step * len(rows)
    hi = max(1.1, max(v for _n_, v, _t in rows) * 1.02)
    x = lambda v: left + (W - left - right) * v / hi
    axis, body = _axis(x, _ticks(hi), top, bottom, lambda t: f"{t:.0%}"), ""
    for i, (name, v, tip) in enumerate(rows):
        y, w = top + i * step + 5, x(v) - left
        cls = "over" if v >= 1 else "base"
        body += (f'<g class="hit" data-tip="{_e(tip)}" tabindex="0"><rect class="pad" x="0" y="{y - 5}" width="{W}" height="{step}"/>'
                 f'<text class="name" x="{left - 8}" y="{y + 11}" text-anchor="end">{_e(_short(name, 33))}</text>'
                 f'<path class="{cls}" d="M{left} {y}h{max(w - 4, 0):.1f}q4 0 4 4v6q0 4 -4 4h-{max(w - 4, 0):.1f}z"/>'
                 f'<text class="value" x="{x(v) + 6:.1f}" y="{y + 11}">{_pct(v)}</text></g>')
    return _svg(bottom + 24, label, axis + _limit_line(x, 1, top, bottom, "Rating 100%") + body)


def _strip(groups: list[tuple[str, list[tuple[float, str, bool]]]], label: str, fmt, limit: tuple[float, str] | None = None) -> str:
    """One row of dots per group, stacked where they would overlap: (value, tooltip, highlighted)."""
    left, right, top, r = 62, 16, 26 if limit else 8, 4
    hi = max(max(v for _g, pts in groups for v, _t, _h in pts) * 1.03, limit[0] * 1.1 if limit else 0)
    x = lambda v: left + (W - left - right) * v / hi
    body, y = "", float(top)
    for name, pts in groups:
        bins: dict[int, list] = defaultdict(list)
        for p in sorted(pts):
            bins[round((x(p[0]) - left) / (2 * r))].append(p)
        tallest = max(len(b) for b in bins.values())
        height = min(max(30, tallest * 2 * r), 84)
        mid = y + height / 2 + 6
        body += f'<text class="name" x="{left - 12}" y="{mid + 4:.1f}" text-anchor="end">{_e(name)}</text>'
        for b, items in sorted(bins.items()):
            gap = min(2 * r, height / len(items))
            for i, (_v, tip, hot) in enumerate(items):
                cy = mid + (i - (len(items) - 1) / 2) * gap
                body += f'<circle class="{"over" if hot else "base"} dot" cx="{left + b * 2 * r}" cy="{cy:.1f}" r="{r}" data-tip="{_e(tip)}"/>'
        y += height + 12
    axis = _axis(x, _ticks(hi), top, y, fmt)
    return _svg(y + 24, label, axis + body + (_limit_line(x, limit[0], top, y, limit[1]) if limit else ""))


def _dumbbells(rows, label: str) -> str:
    """Load as a share of firm capacity, now and forecast: (name, now, forecast or None, tooltip)."""
    left, right, top, step = 214, 20, 24, 24
    bottom = top + step * len(rows)
    values = [v for _name, a, b, _t in rows for v in (a, b) if v is not None]
    hi = max(1.1, max(values) * 1.03)
    x = lambda v: left + (W - left - right) * v / hi
    body = _axis(x, _ticks(hi), top, bottom, lambda t: f"{t:.0%}") + _limit_line(x, 1, top, bottom, "Firm capacity")
    for i, (name, now, then, tip) in enumerate(rows):
        y = top + i * step + 12
        body += (f'<g class="hit" data-tip="{_e(tip)}" tabindex="0"><rect class="pad" x="0" y="{y - 12}" width="{W}" height="{step}"/>'
                 f'<text class="name" x="{left - 8}" y="{y + 4}" text-anchor="end">{_e(_short(name, 33))}</text>')
        if then is not None:
            body += (f'<line class="join" x1="{x(now):.1f}" x2="{x(then):.1f}" y1="{y}" y2="{y}"/>'
                     f'<circle class="next ring" cx="{x(then):.1f}" cy="{y}" r="5"/>')
        body += f'<circle class="base ring" cx="{x(now):.1f}" cy="{y}" r="5"/></g>'
    return _svg(bottom + 24, label, body)


def _figure(title: str, sub: str, chart: str, legend=()) -> str:
    keys = "".join(f'<span class="key"><i class="{c}"></i>{_e(t)}</span>' for c, t in legend)
    return (f'<figure><figcaption><b>{_e(title)}</b><span>{_e(sub)}</span></figcaption>'
            f'{f"<div class=legend>{keys}</div>" if keys else ""}<div class="plot">{chart}</div></figure>')


def _by_voltage(items, kv, point):
    groups = defaultdict(list)
    for r in items:
        if kv(r):
            groups[kv(r)].append(point(r))
    return [(f"{u:g} kV", groups[u]) for u in sorted(groups, reverse=True)]


def _charts(r: Result) -> str:
    out = []
    good = [d for d in r.duty if not d.rating_suspect]
    colours = (("base", "Below rating"), ("over", "At or above rating"))
    worst: dict[str, object] = {}
    for d in good:   # sorted worst first
        worst.setdefault(d.substation, d)
    if worst:
        rows = [(s, d.utilisation, f"{s}\n{d.breaker}\n{d.quantity.capitalize()} duty {d.duty_ka:g} kA of {d.rating_ka:g} kA "
                                   f"({_pct(d.utilisation)}), {FAULT_NAMES.get(d.fault, d.fault)}") for s, d in list(worst.items())[:TOP]]
        out.append(_figure("Highest switchgear duty by substation",
                           f"Worst breaker at each, as a share of its recorded rating. Top {len(rows)} of {_plural(len(worst), 'substation')}.",
                           _bars(rows, "Highest switchgear duty by substation"), colours))
    breaking = [d for d in good if d.quantity == "breaking"]
    groups = _by_voltage(breaking, lambda d: d.kv, lambda d: (
        d.utilisation, f"{d.substation}\n{d.breaker}\n{d.duty_ka:g} kA of {d.rating_ka:g} kA ({_pct(d.utilisation)})", d.utilisation >= 1))
    if groups:
        out.append(_figure("Every breaker's breaking duty", "One dot per breaker, by voltage. Duty as a share of its recorded rating.",
                           _strip(groups, "Breaking duty of every breaker by voltage", lambda t: f"{t:.0%}", (1, "Rating 100%")), colours))
    groups_by_name: dict[str, object] = {}
    def tightest(h):
        now = h.max_load_mva / h.firm_mva
        firm = h.firm_mva if h.forecast_firm_mva is None else h.forecast_firm_mva
        then = h.forecast_load_mva / firm if h.forecast_load_mva is not None and firm > 0 else None
        return now, then
    for h in sorted((h for h in r.headroom if h.firm_mva > 0), key=lambda h: -max(v for v in tightest(h) if v is not None)):
        groups_by_name.setdefault(h.demand_group, h)
    if groups_by_name:
        rows, date = [], ""
        for name, h in list(groups_by_name.items())[:TOP]:
            now, then = tightest(h)
            tip = f"{name} ({h.season})\nNow: {h.max_load_mva:g} of {h.firm_mva:g} MVA firm ({_pct(now)})"
            if then is not None:
                date = h.forecast_date[:4]
                tip += f"\n{date}: {h.forecast_load_mva:g} MVA ({_pct(then)})"
            rows.append((name, now, then, tip))
        out.append(_figure("Tightest demand groups", "Maximum load as a share of firm capacity, in each group's tighter season. "
                           f"Top {len(rows)} of {_plural(len(groups_by_name), 'group')}.",
                           _dumbbells(rows, "Demand groups closest to firm capacity"),
                           (("base", "Now"), ("next", f"Forecast {date}")) if date else ()))
    bars = [f for f in r.faults if f.busbar and f.three_phase_ka] or [f for f in r.faults if f.three_phase_ka]
    groups = _by_voltage(bars, lambda f: f.kv, lambda f: (
        f.three_phase_ka, f"{f.substation or f.node}\n{f.node}\n{f.three_phase_ka:g} kA, {_n(f.three_phase_mva, 0)} MVA", False))
    if groups:
        out.append(_figure("Three-phase fault levels", "One dot per busbar node, by voltage. Published symmetrical breaking current, kA.",
                           _strip(groups, "Three-phase fault level of every busbar by voltage", lambda t: f"{t:g}")))
    return f'<div class="charts">{"".join(out)}</div>' if out else ""


# ---------------------------------------------------------------- tables

def _table(title: str, note: str, headers: list[str], rows: list[list], left: int, total: int | None = None) -> str:
    """Filterable, sortable table. The first `left` columns are text; the rest are right-aligned."""
    if not rows:
        return ""
    total = total or len(rows)
    if total > len(rows):
        note += f" Showing {len(rows):,} of {total:,}; the CSV has them all."
    th = "".join(f'<th{"" if i < left else " class=r"} aria-sort="none"><button>{_e(h)}</button></th>' for i, h in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td{"" if i < left else " class=r"}>{c}</td>' for i, c in enumerate(row)) + "</tr>" for row in rows)
    return (f'<details class="table"><summary><b>{_e(title)}</b> <span class="count">{total:,}</span></summary><p class="muted">{_e(note)}</p>'
            f'<label class="filter">Filter <input type="search" placeholder="Name, voltage…"></label> <span class="muted shown" aria-live="polite"></span>'
            f'<div class="wrap" tabindex="0"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div></details>')


def _util(u: float) -> str:
    cls = "hot" if u >= 1 else "warm" if u >= DUTY_ATTENTION else ""
    return f'<span class="{cls}">{_pct(u)}</span>' if cls else _pct(u)


def _signed(v) -> str:
    return "" if v is None else f'<span class="hot">{v:,.1f}</span>' if v < 0 else f"{v:,.1f}"


def _tables(r: Result) -> str:
    by_sub: dict[str, list] = defaultdict(list)
    for d in r.duty:
        if not d.rating_suspect:
            by_sub[d.substation].append(d)
    subs = sorted(by_sub.items(), key=lambda kv: -kv[1][0].utilisation)
    return "".join((
        _table("Switchgear duty by substation", "Breakers whose making rating looks wrong are left out of making duty.",
               ["Substation", "Worst breaker", "Breakers", "At 95% or more", "At 100% or more", "Worst breaking", "Worst making"],
               [[_e(s), _e(ds[0].breaker), len({d.breaker_id for d in ds}), len({d.breaker_id for d in ds if d.utilisation >= DUTY_ATTENTION}),
                 len({d.breaker_id for d in ds if d.utilisation >= 1})]
                + [_util(max(q)) if (q := [d.utilisation for d in ds if d.quantity == k]) else "" for k in ("breaking", "making")]
                for s, ds in subs[:MAX_ROWS]], 2, len(subs)),
        _table("Every breaker's duty", "Worst published fault at either terminal against the recorded rating.",
               ["Substation", "Breaker", "Fault", "Duty", "kV", "Duty kA", "Rating kA", "Share of rating"],
               [[_e(d.substation), _e(d.breaker), _e(FAULT_NAMES.get(d.fault, d.fault)),
                 _e(d.quantity + (" (suspect rating)" if d.rating_suspect else "")), "" if d.kv is None else f"{d.kv:g}",
                 _n(d.duty_ka, 2), _n(d.rating_ka, 2), _pct(d.utilisation) if d.rating_suspect else _util(d.utilisation)] for d in r.duty[:MAX_ROWS]], 4, len(r.duty)),
        _table("Demand headroom", "Firm capacity less maximum load. Negative means loaded above firm capacity.",
               ["Demand group", "Season", "Firm MVA", "Max load MVA", "Headroom MVA", "Forecast load MVA", "Forecast headroom MVA"],
               [[_e(h.demand_group), _e(h.season), _n(h.firm_mva), _n(h.max_load_mva), _signed(h.headroom_mva), _n(h.forecast_load_mva),
                 _signed(h.forecast_headroom_mva)] for h in r.headroom[:MAX_ROWS]], 2, len(r.headroom)),
        _table("Transformers", "Rating is the lowest seasonal limit in the normal power direction. Impedance is on that rating.",
               ["Transformer", "Substation", "HV kV", "LV kV", "Rating MVA", "ratedS MVA", "Impedance %"],
               [[_e(t.transformer), _e(t.substation), "" if t.hv_kv is None else f"{t.hv_kv:g}", "" if t.lv_kv is None else f"{t.lv_kv:g}",
                 _n(t.limit_mva), _n(t.rated_s_mva), _n(t.z_percent)] for t in r.transformers[:MAX_ROWS]], 2, len(r.transformers)),
        _table("Line ratings", "Current rating by season. MVA is at the lowest rating and nominal voltage. Ends at a tee or pole show the node name.",
               ["Line", "From", "To", "kV", "Length km", "Spring A", "Summer A", "Autumn A", "Winter A", "Lowest MVA"],
               [[_e(x.line), _e(x.from_end), _e(x.to_end), "" if x.kv is None else f"{x.kv:g}", _n(x.length_km, 2),
                 _n(x.spring_a, 0), _n(x.summer_a, 0), _n(x.autumn_a, 0), _n(x.winter_a, 0), _n(x.lowest_mva)] for x in r.lines[:MAX_ROWS]], 3, len(r.lines)),
        _table("Fault levels", "As published. MVA is worked out from the three-phase current and nominal voltage.",
               ["Substation", "Node", "Busbar", "kV", "3-phase kA", "3-phase MVA", "Peak kA", "1-phase kA", "X/R"],
               [[_e(f.substation), _e(f.node), "yes" if f.busbar else "", "" if f.kv is None else f"{f.kv:g}", _n(f.three_phase_ka, 2),
                 _n(f.three_phase_mva, 0), _n(f.peak_ka, 2), _n(f.single_phase_ka, 2), _n(f.x_over_r)] for f in r.faults[:MAX_ROWS]], 3, len(r.faults)),
    ))


# ---------------------------------------------------------------- page

def _tiles(r: Result) -> str:
    tiles = []
    worst: dict[str, float] = {}
    for d in r.duty:
        if not d.rating_suspect:
            worst[d.breaker_id] = max(d.utilisation, worst.get(d.breaker_id, 0))
    if worst:
        over, near = sum(u >= 1 for u in worst.values()), sum(DUTY_ATTENTION <= u < 1 for u in worst.values())
        tiles.append((over, "breakers at or above a recorded rating", f"Breaking or making. {near:,} more at 95% or above, of {len(worst):,} assessed"))
    if r.headroom:
        groups = {h.demand_group for h in r.headroom}
        over_now = {h.demand_group for h in r.headroom if h.headroom_mva < 0}
        soon = {h.demand_group for h in r.headroom if (h.forecast_headroom_mva or 0) < 0} - over_now
        dated = next((h.forecast_date[:4] for h in r.headroom if h.forecast_date), "")
        tiles.append((len(over_now), "demand groups above firm capacity",
                      (f"{len(soon):,} more by {dated}, of {len(groups):,}" if dated else f"of {len(groups):,} groups")))
    errors = [f for f in r.findings if f.severity == "error"]
    tiles.append((len(errors), "kinds of error that would break a study", ", ".join(f.code for f in errors) or "None found"))
    if r.usability:
        low = min(r.usability, key=lambda u: u.share)
        tiles.append((_pct(low.share), f"usable: {low.what[0].lower() + low.what[1:]}", "The weakest kind of data in this model" if low.share < 1 else "Everything checked is usable"))
    return '<div class="tiles">' + "".join(
        f'<div class="tile"><strong>{v if isinstance(v, str) else format(v, ",")}</strong><b>{_e(t)}</b><span>{_e(s)}</span></div>' for v, t, s in tiles) + "</div>"


def _usability(r: Result) -> str:
    if not r.usability:
        return ""
    rows = "".join(f'<li><span>{_e(u.what)}<small>{_e(u.note)}</small></span><span class="meter" aria-hidden="true"><i style="width:{100 * u.share:.1f}%"></i></span>'
                   f'<span class="r"><b>{_pct(u.share)}</b><small>{u.usable:,} of {u.total:,}</small></span></li>' for u in r.usability)
    return f'<h3>How much of the data can be used</h3><ul class="usability">{rows}</ul>'


def _findings(r: Result) -> str:
    out = []
    for f in r.findings:
        ex = ""
        if f.examples:
            keys = list(f.examples[0])
            head = "".join(f"<th>{_e(k.replace('_', ' '))}</th>" for k in keys)
            body = "".join("<tr>" + "".join(f"<td>{_e(e.get(k))}</td>" for k in keys) + "</tr>" for e in f.examples)
            ex = (f'<details><summary>{"First " if f.count > len(f.examples) else ""}{_plural(len(f.examples), "example")}</summary>'
                  f'<div class="wrap" tabindex="0"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div></details>')
        out.append(f'<li class="{f.severity}"><div class="fh"><span class="badge">{LABEL[f.severity]}</span><b>{_e(f.title)}</b>'
                   f'<code>{_e(f.code)}</code><span class="count">{f.count:,}</span></div><p>{_e(f.detail)}</p>{ex}</li>')
    return f'<h3>Findings</h3><ul class="findings">{"".join(out)}</ul>'


def _changes(r: Result) -> str:
    c = r.changes
    if not c:
        return ""
    items = []
    for verb, group in (("Added", c.added), ("Removed", c.removed)):
        for cls, names in group.items():
            more = f" and {len(names) - 8:,} more" if len(names) > 8 else ""
            items.append(f"<li><b>{verb}: {_plural(len(names), CLASS_NAMES.get(cls, cls))}</b> <span class=muted>{_e(', '.join(names[:8]) + more)}</span></li>")
    if not items:
        items.append("<li>No equipment added or removed.</li>")
    if c.renewed:
        same = ", ".join(_plural(n, CLASS_NAMES.get(cls, cls)) for cls, n in c.renewed.items())
        items.append(f"<li><b>Same name, new id: {_e(same)}</b> <span class=muted>Treated as the same item, not as added and removed.</span></li>")
    ratings = _table("Equipment whose rating changes", "Lowest seasonal rating for transformers and lines, breaking rating for breakers. "
                     "A new id often means the item itself is replaced.", ["Equipment", "Kind", "New id", "Unit", "Now", "Future", "Change"],
                     [[_e(x["name"]), _e(CLASS_NAMES.get(x["class"], x["class"])), "yes" if x["new_id"] else "", x["unit"], f'{x["now"]:g}', f'{x["future"]:g}',
                       f'{x["change"]:+.0%}'] for x in c.ratings[:MAX_ROWS]], 4, len(c.ratings)).replace("<details class=\"table\">", "<details class=\"table\" open>")
    table = _table("Busbars whose fault level changes by 5% or more", "Matched by id, or by name where the id changed.", ["Node", "kV", "Now kA", "Future kA", "Change"],
                   [[_e(f["node"]), "" if f["kV"] is None else f'{f["kV"]:g}', _n(f["now_kA"], 2), _n(f["future_kA"], 2), f'{f["change"]:+.0%}'] for f in c.fault_levels[:MAX_ROWS]],
                   1, len(c.fault_levels))
    return f'<h3>Changes from {_e(c.against)}</h3><ul class="changes">{"".join(items)}</ul>{ratings}{table}'


def _areas(results: list[Result]) -> str:
    names, measures = side_by_side(results)
    if not names:
        return ""

    def cell(v: float | None, share: bool) -> str:
        if v is None:
            return "<td class=r></td>"
        if not share:
            return f"<td class=r>{v:,.0f}</td>"
        text = "100%" if v >= 1 else f"{min(100 * v, 99.9):.1f}%"
        return f'<td class=r>{text}<span class="meter" aria-hidden="true"><i style="width:{100 * v:.1f}%"></i></span></td>'

    head = "".join(f"<th class=r>{_e(n)}</th>" for n in names)
    body = "".join(f"<tr><td>{_e(what)}</td>{''.join(cell(v, share) for v in values)}</tr>" for what, values, share in measures)
    return (f'<section id="areas"><h2>Areas side by side</h2><p class="muted">Existing networks. A difference can come from how each area is '
            f'modelled or recorded as much as from the network itself.</p><div class="wrap areas" tabindex="0"><table><thead><tr><th></th>{head}</tr></thead>'
            f'<tbody>{body}</tbody></table></div></section>')


def _model(r: Result, i: int) -> str:
    s = r.summary
    meta = " · ".join(filter(None, (f"published {s['created'][:10]}" if s["created"] else "", f"{s['nodes']:,} nodes", f"{s['line_sections']:,} line sections",
                                    f"{s['transformers']:,} transformers", f"{s['breakers']:,} breakers", "profiles: " + ", ".join(s["profiles"]))))
    return (f'<section id="m{i}"><h2>{_e(s["model"])}</h2><p class="muted">{_e(meta)}</p>{_tiles(r)}{_changes(r)}{_charts(r)}{_usability(r)}{_findings(r)}'
            f'<h3>Tables</h3>{_tables(r) or "<p class=muted>This model has no switchgear, demand, transformer or fault data.</p>"}</section>')


CSS = """
:root{color-scheme:light dark;--bg:#f4f6f5;--card:#fff;--ink:#18211f;--ink2:#56625e;--line:#dce2df;--grid:#e6eae8;--base:#257de0;--next:#f47230;--over:#dc3c3d;--info:#56625e;--hot:#fde3e1;--warm:#fdefc9;--panel:#18211f;--on:#e7eae8;--lamp:#f2a900;--link:#7a3b26}
@media (prefers-color-scheme:dark){:root{--bg:#101614;--card:#191f1d;--ink:#e7eae8;--ink2:#9faaa6;--line:#313a37;--grid:#2a322f;--base:#338ced;--next:#e76624;--over:#e4504f;--info:#9faaa6;--hot:#5a1f1b;--warm:#4c3808;--panel:#0b100e;--link:#e2a58d}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--bg)}
header{background:var(--panel);color:var(--on);border-bottom:4px solid var(--lamp);padding:26px 0}.in,main{max-width:1120px;margin:0 auto;padding:0 20px}
h1{margin:0;font-size:26px;line-height:1.2}header p{margin:8px 0 0;max-width:76ch;color:#b9c3bf}header a{color:var(--on)}
nav{margin-top:14px;display:flex;flex-wrap:wrap;gap:8px}nav a{border:1px solid #4a5753;border-radius:4px;padding:4px 10px;text-decoration:none}nav a:hover{border-color:var(--lamp)}
section{padding:10px 0 36px}section+section{border-top:1px solid var(--line)}h2{font-size:22px;margin:26px 0 2px}h3{font-size:17px;margin:34px 0 10px}p{margin:4px 0}a{color:var(--link)}
.muted,small{color:var(--ink2)}small{display:block;font-size:12.5px}ul{list-style:none;margin:0;padding:0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:18px 0}.tile{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:14px 16px}
.tile strong{display:block;font-size:34px;line-height:1.1;font-weight:650}.tile b{display:block;font-weight:600;margin-top:4px}.tile span{color:var(--ink2);font-size:13px}
.charts{columns:2 440px;column-gap:12px}figure{margin:0 0 12px;break-inside:avoid;background:var(--card);border:1px solid var(--line);border-radius:6px;padding:14px 16px}
figcaption b{display:block}figcaption span{color:var(--ink2);font-size:13px}.legend{display:flex;gap:16px;font-size:13px;margin-top:8px}.key i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
i.base{background:var(--base)}i.next{background:var(--next)}i.over{background:var(--over)}.plot{overflow-x:auto}svg{display:block;width:100%;min-width:480px;height:auto;margin-top:10px}
svg text{font-size:12.5px;fill:var(--ink)}svg .tick{fill:var(--ink2);font-size:12px}svg .strong{font-weight:600}svg .value{paint-order:stroke;stroke:var(--card);stroke-width:4px}.grid{stroke:var(--grid)}.limit{stroke:var(--ink2);stroke-width:1.5;stroke-dasharray:6 4}
path.base,circle.base{fill:var(--base)}path.over,circle.over{fill:var(--over)}circle.next{fill:var(--next)}.ring{stroke:var(--card);stroke-width:2}.dot{stroke:var(--card);stroke-width:1}.join{stroke:var(--ink2);stroke-width:2;opacity:.5}
.pad{fill:transparent}.hit:hover .pad,.hit:focus .pad{fill:var(--grid);opacity:.6}.hit:focus{outline:none}.dot:hover{stroke:var(--ink);stroke-width:2}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--panel);color:var(--on);padding:8px 10px;border-radius:4px;font-size:13px;white-space:pre-line;max-width:320px;display:none}
.usability{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:4px 16px}.usability li{display:grid;grid-template-columns:minmax(150px,280px) 1fr 110px;gap:16px;align-items:center;padding:8px 0}.usability li+li{border-top:1px solid var(--grid)}
.meter{height:8px;background:var(--grid);border-radius:4px;overflow:hidden}.meter i{display:block;height:100%;background:var(--base)}
.wrap.areas{background:var(--card);max-height:none}.areas .meter{display:block;height:4px;margin:2px 0 0 auto;max-width:120px}
.findings li{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:12px 16px;margin:8px 0}.fh{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.badge{font-size:12px;font-weight:650;border-radius:3px;padding:1px 7px;border:1px solid var(--info)}.error .badge{background:var(--hot);border-color:var(--over)}.warning .badge{background:var(--warm);border-color:var(--lamp)}
code{font:12.5px ui-monospace,Consolas,monospace;color:var(--ink2)}.fh .count{margin-left:auto}.count{font-variant-numeric:tabular-nums;font-weight:600}.findings p{max-width:90ch}.changes li{padding:4px 0}
summary{cursor:pointer}.table{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:10px 16px;margin:8px 0}.table>summary .count{color:var(--ink2);margin-left:6px}
.filter input{font:inherit;color:inherit;background:var(--bg);border:1px solid var(--ink2);border-radius:4px;padding:4px 8px;margin:8px 6px 8px 4px;width:min(260px,60vw)}
.wrap{max-height:520px;overflow:auto;border:1px solid var(--line);margin-top:6px}table{border-collapse:collapse;width:100%;font-size:13.5px;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:5px 10px;border-bottom:1px solid var(--grid)}th{position:sticky;top:0;background:var(--card);white-space:nowrap;box-shadow:0 1px var(--line)}.r{text-align:right}
th button{all:unset;cursor:pointer;font-weight:600}th button:focus-visible{outline:2px solid var(--base)}th[aria-sort=ascending] button:after{content:" \\2191"}th[aria-sort=descending] button:after{content:" \\2193"}
.hot,.warm{padding:1px 5px;border-radius:3px}.hot{background:var(--hot)}.warm{background:var(--warm)}
@media (max-width:560px){.usability li{grid-template-columns:1fr 84px}.meter{grid-column:1/3;grid-row:2}}
@media print{header{color:#000;background:none}header p{color:#000}.filter,.shown,nav{display:none}.wrap{max-height:none;overflow:visible}figure,.findings li{break-inside:avoid}}
"""

JS = """
(()=>{const tip=document.createElement('div');tip.id='tip';document.body.append(tip);
const show=(t,x,y)=>{tip.textContent=t;tip.style.display='block';const r=tip.getBoundingClientRect();
tip.style.left=Math.max(8,Math.min(x+14,innerWidth-r.width-8))+'px';tip.style.top=(y+18+r.height>innerHeight?y-r.height-12:y+18)+'px'};
const hide=()=>tip.style.display='none';
document.addEventListener('pointermove',e=>{const t=e.target.closest&&e.target.closest('[data-tip]');t?show(t.dataset.tip,e.clientX,e.clientY):hide()});
document.addEventListener('focusin',e=>{const t=e.target.closest('[data-tip]');if(t){const r=t.getBoundingClientRect();show(t.dataset.tip,r.left+r.width/2,r.bottom-14)}});
document.addEventListener('focusout',hide);
document.querySelectorAll('details.table').forEach(d=>{const body=d.querySelector('tbody'),rows=[...body.rows],box=d.querySelector('input'),shown=d.querySelector('.shown');let text;
box.addEventListener('input',()=>{text=text||rows.map(r=>r.textContent.toLowerCase());const q=box.value.toLowerCase().split(/\\s+/).filter(Boolean);let n=0;
rows.forEach((r,i)=>{const ok=q.every(w=>text[i].includes(w));r.hidden=!ok;n+=ok});shown.textContent=q.length?n+' of '+rows.length+' shown':''});
d.querySelectorAll('th').forEach(th=>th.addEventListener('click',()=>{const i=th.cellIndex,num=th.classList.contains('r'),dir=th.getAttribute('aria-sort')===(num?'descending':'ascending')?(num?1:-1):(num?-1:1);
const val=r=>{const t=r.cells[i].textContent;return num?(t===''?null:parseFloat(t.replace(/[,%]/g,''))):t.toLowerCase()};
d.querySelectorAll('th').forEach(o=>o.setAttribute('aria-sort','none'));th.setAttribute('aria-sort',dir>0?'ascending':'descending');
const keyed=rows.map(r=>[val(r),r]);keyed.sort(([a],[b])=>a===null?(b===null?0:1):b===null?-1:(num?a-b:a.localeCompare(b,undefined,{numeric:true}))*dir);body.append(...keyed.map(k=>k[1]))}))})})();
"""


def to_html(results: list[Result]) -> str:
    areas = _areas(results)
    nav = ('<a href="#areas">Side by side</a>' if areas else "") + "".join(f'<a href="#m{i}">{_e(r.summary["model"])}</a>' for i, r in enumerate(results)) if len(results) > 1 else ""
    demo = any(r.summary["licence_area"] == "DEMO" for r in results)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>ltds-check report</title><style>{CSS}</style></head><body>
<header><div class="in"><h1>ltds-check report</h1>
<p>{"<b>This is an invented network, not a real one.</b> " if demo else ""}These checks use only what the network operator published. A finding is a question to ask the
operator, not proof of a problem, and no substitute for their own studies. <a href="https://github.com/aranganrishikesh/ltds-check/blob/main/docs/CHECKS.md" target="_blank" rel="noopener">What each check means</a></p>
{f"<nav>{nav}</nav>" if nav else ""}</div></header>
<main>{areas}{''.join(_model(r, i) for i, r in enumerate(results))}
<p class="muted">Made with ltds-check {__version__}.</p></main>
<script>{JS}</script></body></html>
"""
