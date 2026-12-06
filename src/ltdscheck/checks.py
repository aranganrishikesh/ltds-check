"""Engineering checks on a GB LTDS CIM model.

Each check returns Findings. Thresholds are deliberately wide: a finding means
"worth a look", not "wrong". docs/CHECKS.md explains each one.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .model import Model
from .topology import Topology, _float, base_voltages

ERROR, WARNING, INFO = "error", "warning", "info"

# Plausible positive-sequence reactance of overhead lines and cables, ohm/km (50 Hz, 11-132 kV).
LINE_X_PER_KM = (0.02, 0.6)
# IEC 62271-100: rated short-circuit making current = 2.5 x breaking (50 Hz); 2.6/2.7 for 60 Hz or
# special X/R. Anything well outside this band is probably a data entry problem.
MAKE_BREAK_RATIO = (2.4, 2.8)
PLACEHOLDER_SWITCH_CURRENT_A = 1.0
DUTY_ATTENTION = 0.95  # NGED: duty above 95% of the recorded rating "indicates that further assessment is required"


@dataclass
class Finding:
    code: str
    severity: str
    title: str
    detail: str
    count: int = 0
    examples: list[dict] = field(default_factory=list)


@dataclass
class DutyRow:
    breaker: str
    substation: str
    node: str
    kv: float | None
    fault: str           # threePhase / singlePhase
    quantity: str        # breaking / making
    duty_ka: float
    rating_ka: float
    rating_suspect: bool

    @property
    def utilisation(self) -> float:
        return self.duty_ka / self.rating_ka


@dataclass
class HeadroomRow:
    demand_group: str
    season: str
    firm_mva: float
    max_load_mva: float

    @property
    def headroom_mva(self) -> float:
        return self.firm_mva - self.max_load_mva


def _ex(model: Model, ids, n=10, **extra):
    out = []
    for i in list(ids)[:n]:
        d = {"name": model.name(i), "class": model.classes.get(i, "")}
        d.update({k: v(i) if callable(v) else v for k, v in extra.items()})
        out.append(d)
    return out


def _substation_of(model: Model, equipment: str) -> str:
    cont = model.get(equipment).get("Equipment.EquipmentContainer", "")
    sub = model.get(cont).get("VoltageLevel.Substation") or (cont if model.classes.get(cont) == "Substation" else "")
    return model.name(sub) if sub else model.name(cont)


# ---------------------------------------------------------------- topology

def check_topology(model: Model, topo: Topology) -> list[Finding]:
    out = []
    dead = [s for s in topo.sections if not topo.infeeds.get(s)]
    sizes = sorted((len(v) for v in topo.sections.values()), reverse=True)
    out.append(Finding("TOPO-000", INFO, "Network sections",
                       f"{len(topo.sections)} sections with normally open switches open "
                       f"({sum(topo.open_switches.values())} open switches). Largest sections: {sizes[:5]} nodes.",
                       len(topo.sections)))
    if dead:
        nodes = [n for s in dead for n in topo.sections[s]]
        out.append(Finding("TOPO-001", ERROR, "Sections with no grid infeed",
                           f"{len(dead)} sections ({len(nodes)} nodes) have no equivalent injection, so nothing supplies "
                           "them in the normal running arrangement. Check for missing infeeds or switches wrongly marked open.",
                           len(dead), _ex(model, nodes)))
    if topo.short_connections:
        out.append(Finding("TOPO-002", WARNING, "Branches or switches connected at one end only",
                           "These should join two nodes but have fewer than two connected terminals.",
                           len(topo.short_connections), _ex(model, topo.short_connections)))
    return out


# ---------------------------------------------------------------- lines

def check_lines(model: Model) -> list[Finding]:
    out = []
    no_len, bad_imp, odd_x, no_zero = [], [], [], []
    has_sc = model.has_profile("shortCircuit")
    for k, a in model.of("ACLineSegment"):
        length = _float(a.get("Conductor.length"))
        r, x = _float(a.get("ACLineSegment.r")), _float(a.get("ACLineSegment.x"))
        if not length:
            no_len.append(k)
        if r is None or x is None or x <= 0 or r < 0:
            bad_imp.append(k)
        elif length and not (LINE_X_PER_KM[0] <= x / length <= LINE_X_PER_KM[1]):
            odd_x.append(k)
        if has_sc and (a.get("ACLineSegment.r0") in (None, "") or a.get("ACLineSegment.x0") in (None, "")):
            no_zero.append(k)
    xk = lambda k: round(_float(model.get(k).get("ACLineSegment.x")) / _float(model.get(k).get("Conductor.length")), 4)
    if no_len:
        out.append(Finding("LINE-001", WARNING, "Line sections with no or zero length",
                           "Impedance per km and length-based checks can't be made for these.", len(no_len), _ex(model, no_len)))
    if bad_imp:
        out.append(Finding("LINE-002", ERROR, "Line sections with missing or non-physical impedance",
                           "r or x is missing, x is zero or negative, or r is negative.", len(bad_imp), _ex(model, bad_imp)))
    if odd_x:
        out.append(Finding("LINE-003", WARNING, "Line reactance per km outside the usual range",
                           f"Positive-sequence reactance is outside {LINE_X_PER_KM[0]}-{LINE_X_PER_KM[1]} ohm/km. "
                           "Often a length in metres instead of km, or impedance entered for the whole circuit.",
                           len(odd_x), _ex(model, odd_x, x_ohm_per_km=xk)))
    if no_zero:
        out.append(Finding("LINE-004", WARNING, "Line sections with no zero-sequence impedance",
                           "Earth-fault levels can't be calculated without r0 and x0.", len(no_zero), _ex(model, no_zero)))
    return out


# ---------------------------------------------------------------- transformers

def check_transformers(model: Model) -> list[Finding]:
    out = []
    ends = list(model.of("PowerTransformerEnd"))
    rated = Counter(a.get("PowerTransformerEnd.ratedS") for _k, a in ends)
    if len(ends) > 10 and rated:
        value, n = rated.most_common(1)[0]
        if n / len(ends) > 0.9:
            out.append(Finding("TX-001", WARNING, "Almost every transformer has the same rated power",
                               f"{n} of {len(ends)} transformer windings have ratedS = {value} MVA. That is usually the "
                               "study's calculation base, not the nameplate rating, so percentage impedance worked out "
                               "from ratedS is wrong. Take ratings from the operational limits instead.", n))
    missing = [k for k, a in ends if not _float(a.get("PowerTransformerEnd.ratedU")) or a.get("PowerTransformerEnd.x") in (None, "")]
    if missing:
        out.append(Finding("TX-002", ERROR, "Transformer windings missing rated voltage or reactance",
                           "Without these the transformer impedance is unknown.", len(missing), _ex(model, missing)))
    return out


# ---------------------------------------------------------------- switchgear

def check_switchgear(model: Model) -> list[Finding]:
    out = []
    for cls in ("Breaker", "Disconnector", "LoadBreakSwitch"):
        items = list(model.of(cls))
        ph = [k for k, a in items if (v := _float(a.get("Switch.ratedCurrent"))) is not None and v <= PLACEHOLDER_SWITCH_CURRENT_A]
        if ph:
            out.append(Finding("SW-001", WARNING, f"{cls} continuous ratings that look like placeholders",
                               f"{len(ph)} of {len(items)} have a rated current of {PLACEHOLDER_SWITCH_CURRENT_A:g} A or less. "
                               "Don't use these values for thermal studies.", len(ph), _ex(model, ph, n=5)))
    odd = []
    for k, a in model.of("Breaker"):
        b, m = _float(a.get("Breaker.shortCircuitBreakingCapacity3Phase")), _float(a.get("Breaker.shortCircuitMakingCapacity3Phase"))
        if b and m and not (MAKE_BREAK_RATIO[0] <= m / b <= MAKE_BREAK_RATIO[1]):
            odd.append(k)
    if odd:
        combos = Counter((model.get(k).get("Breaker.shortCircuitBreakingCapacity3Phase"),
                          model.get(k).get("Breaker.shortCircuitMakingCapacity3Phase")) for k in odd)
        out.append(Finding("SW-002", WARNING, "Breaker making rating doesn't match its breaking rating",
                           "Making capacity is normally 2.5 times the breaking capacity (IEC 62271-100; 2.6-2.7 for "
                           "60 Hz or high X/R). Most common (breaking kA, making kA) pairs: "
                           + ", ".join(f"{b}/{m} x{n}" for (b, m), n in combos.most_common(4)) + ". Making duty for "
                           "these breakers is reported but marked as based on a suspect rating.",
                           len(odd), _ex(model, odd, n=5)))
    if model.has_profile("shortCircuit"):
        unrated = [k for k, a in model.of("Breaker") if not _float(a.get("Breaker.shortCircuitBreakingCapacity3Phase"))]
        if unrated:
            out.append(Finding("SW-003", WARNING, "Breakers with no short-circuit rating",
                               "Switchgear duty can't be assessed for these.", len(unrated), _ex(model, unrated)))
    return out


# ---------------------------------------------------------------- fault levels

def _results_by_node(model: Model) -> dict[str, dict[str, dict]]:
    res: dict[str, dict[str, dict]] = defaultdict(dict)
    for _k, a in model.of("ShortCircuitResultNode"):
        kind = a.get("ShortCircuitResult.faultKind", "").split("#")[-1].split(".")[-1]
        node = a.get("ShortCircuitResultNode.ConnectivityNode")
        if node and kind:
            res[node][kind] = a
    return res


def check_fault_results(model: Model, topo: Topology) -> list[Finding]:
    if not model.has_profile("shortCircuitResult"):
        return []
    out = []
    res = _results_by_node(model)
    ratios, bad = [], []
    for node, kinds in res.items():
        a, u = kinds.get("threePhase"), topo.node_voltage.get(node)
        if not a or not u:
            continue
        r, x = _float(a.get("ShortCircuitResultNode.systemR")), _float(a.get("ShortCircuitResultNode.systemX"))
        ib, ip = _float(a.get("ShortCircuitResult.symmetricalBreakingCurrent")), _float(a.get("ShortCircuitResult.peakCurrent"))
        if not ib or not ip or r is None or not x:
            continue
        ik = 1.1 * u / (math.sqrt(3) * math.hypot(r, x))  # IEC 60909 initial current, c = 1.1
        kappa = 1.02 + 0.98 * math.exp(-3 * r / x)
        rb, rp = ib / ik, ip / (kappa * math.sqrt(2) * ik)
        ratios.append(rp)
        if rb > 1.05 or rp < 0.8 or rp > 1.1:
            bad.append((node, round(rb, 3), round(rp, 3)))
    if ratios:
        s = sorted(ratios)
        out.append(Finding("FL-000", INFO, "Published fault results checked against their own source impedance",
                           f"For {len(s)} nodes the published peak current was compared with the IEC 60909 value from the "
                           f"published source R and X (c = 1.1). Ratio: median {s[len(s) // 2]:.2f}, "
                           f"5th-95th percentile {s[len(s) // 20]:.2f}-{s[-max(1, len(s) // 20)]:.2f}.", len(s)))
    if bad:
        out.append(Finding("FL-001", WARNING, "Fault results that don't match their own source impedance",
                           "Breaking current above the IEC 60909 initial current, or peak current more than 10-20% away "
                           "from the IEC peak-factor estimate.", len(bad),
                           [{"name": model.name(n), "breaking_over_initial": rb, "peak_ratio": rp} for n, rb, rp in bad[:10]]))
    busbar_nodes = {n for k, _a in model.of("BusbarSection") for n in topo.nodes_of(k)}
    missing = sorted(busbar_nodes - set(res))
    if missing:
        out.append(Finding("FL-002", WARNING, "Busbars with no published fault level",
                           "These busbar nodes have no short-circuit result.", len(missing), _ex(model, missing)))
    return out


def switchgear_duty(model: Model, topo: Topology) -> list[DutyRow]:
    """Worst published fault duty at each breaker's terminals against its recorded ratings."""
    if not (model.has_profile("shortCircuitResult") and model.has_profile("shortCircuit")):
        return []
    res = _results_by_node(model)
    rows = []
    for k, a in model.of("Breaker"):
        b3, m3 = _float(a.get("Breaker.shortCircuitBreakingCapacity3Phase")), _float(a.get("Breaker.shortCircuitMakingCapacity3Phase"))
        b1, m1 = _float(a.get("Breaker.shortCircuitBreakingCapacity1Phase")), _float(a.get("Breaker.shortCircuitMakingCapacity1Phase"))
        suspect = bool(b3 and m3 and not (MAKE_BREAK_RATIO[0] <= m3 / b3 <= MAKE_BREAK_RATIO[1]))
        best: dict[str, DutyRow] = {}
        for node in topo.nodes_of(k):
            for kind, rating_b, rating_m in (("threePhase", b3, m3), ("singlePhase", b1, m1)):
                s = res.get(node, {}).get(kind)
                if not s:
                    continue
                for quantity, field_, rating in (("breaking", "symmetricalBreakingCurrent", rating_b),
                                                 ("making", "peakCurrent", rating_m)):
                    v = _float(s.get("ShortCircuitResult." + field_))
                    if not v or not rating:
                        continue
                    row = DutyRow(model.name(k), _substation_of(model, k), model.name(node), topo.node_voltage.get(node),
                                  kind, quantity, v, rating, suspect and quantity == "making")
                    if quantity not in best or row.utilisation > best[quantity].utilisation:
                        best[quantity] = row
        rows.extend(best.values())
    rows.sort(key=lambda r: -r.utilisation)
    return rows


def check_duty(rows: list[DutyRow]) -> list[Finding]:
    if not rows:
        return []
    out = []
    for quantity in ("breaking", "making"):
        q = [r for r in rows if r.quantity == quantity and not r.rating_suspect]
        over = [r for r in q if r.utilisation >= 1]
        attn = [r for r in q if r.utilisation >= DUTY_ATTENTION]
        if attn:
            subs = sorted({r.substation for r in attn})
            out.append(Finding(f"DUTY-{'B' if quantity == 'breaking' else 'M'}", WARNING,
                               f"Switchgear {quantity} duty at or above {DUTY_ATTENTION:.0%} of the recorded rating",
                               f"{len(attn)} breakers at {len(subs)} substations ({len(over)} at or above 100%). "
                               "This compares the network operator's own published fault levels with its own published "
                               "ratings. It is not proof of overstressed switchgear: ratings may be conservative or "
                               "under review, and the operator should be asked before relying on it."
                               + (" Breakers whose making rating looks wrong (SW-002) are left out here." if quantity == "making" else ""),
                               len(attn),
                               [{"substation": r.substation, "breaker": r.breaker, "kV": r.kv, "fault": r.fault,
                                 "duty_kA": r.duty_ka, "rating_kA": r.rating_ka, "utilisation": round(r.utilisation, 3)}
                                for r in attn[:10]]))
    return out


# ---------------------------------------------------------------- demand capacity

def demand_headroom(model: Model) -> list[HeadroomRow]:
    firm = {a.get("FirmCapacity.DemandGroup"): a for _k, a in model.of("FirmCapacity")}
    load = {a.get("MaxNonCoincidentLoad.DemandGroup"): a for _k, a in model.of("MaxNonCoincidentLoad")}
    rows = []
    for g, _a in model.of("DemandGroup"):
        f, m = firm.get(g, {}), load.get(g, {})
        for season in ("Winter", "Summer"):
            fv, mv = _float(f.get("FirmCapacity.firmCapacity" + season)), _float(m.get("MaxNonCoincidentLoad.maxLoading" + season))
            if fv is not None and mv is not None:
                rows.append(HeadroomRow(model.name(g), season.lower(), fv, mv))
    rows.sort(key=lambda r: r.headroom_mva)
    return rows


def check_capacity(rows: list[HeadroomRow]) -> list[Finding]:
    over = [r for r in rows if r.headroom_mva < 0]
    if not over:
        return []
    return [Finding("CAP-001", WARNING, "Demand groups loaded above firm capacity",
                    "The published maximum load is higher than the firm capacity (the capacity left after the worst "
                    "single outage). Usually managed operationally or by planned reinforcement; worth asking about "
                    "before planning a new demand connection here.", len(over),
                    [{"demand_group": r.demand_group, "season": r.season, "firm_MVA": r.firm_mva,
                      "max_load_MVA": r.max_load_mva, "headroom_MVA": round(r.headroom_mva, 2)} for r in over[:10]])]


# ---------------------------------------------------------------- all

def summary(model: Model) -> dict:
    return {
        "model": model.label,
        "licence_area": model.licence_area,
        "kind": model.kind,
        "scenario_time": model.scenario_time,
        "profiles": model.profiles,
        "nodes": model.count("ConnectivityNode"),
        "line_sections": model.count("ACLineSegment"),
        "transformers": model.count("PowerTransformer"),
        "breakers": model.count("Breaker"),
        "substations": model.count("Substation"),
        "demand_groups": model.count("DemandGroup"),
        "created": max((h.created for h in model.headers), default=""),
    }


_ORDER = {ERROR: 0, WARNING: 1, INFO: 2}


def run_all(model: Model, topo: Topology | None = None):
    """Run every check. Returns (summary, findings, switchgear duty rows, demand headroom rows)."""
    from .topology import build
    topo = topo or build(model)
    duty = switchgear_duty(model, topo)
    headroom = demand_headroom(model)
    findings = (check_topology(model, topo) + check_lines(model) + check_transformers(model) + check_switchgear(model)
                + check_fault_results(model, topo) + check_duty(duty) + check_capacity(headroom))
    findings.sort(key=lambda f: (_ORDER[f.severity], f.code))
    return summary(model), findings, duty, headroom


__all__ = ["Finding", "DutyRow", "HeadroomRow", "run_all", "switchgear_duty", "demand_headroom", "base_voltages"]
