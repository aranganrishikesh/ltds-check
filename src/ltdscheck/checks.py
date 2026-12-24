"""Engineering checks on a GB LTDS CIM model.

Each check returns Findings. Thresholds are deliberately wide: a finding means
"worth a look", not "wrong". docs/CHECKS.md explains each one.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .model import Model
from .topology import Topology, _float, base_voltages, build, substation_of

ERROR, WARNING, INFO = "error", "warning", "info"

# Plausible positive-sequence reactance of overhead lines and cables, ohm/km (50 Hz, 11-132 kV).
LINE_X_PER_KM = (0.02, 0.6)
# IEC 62271-100: rated short-circuit making current = 2.5 x breaking (50 Hz); 2.6/2.7 for 60 Hz or
# special X/R. Anything well outside this band is probably a data entry problem.
MAKE_BREAK_RATIO = (2.4, 2.8)
PLACEHOLDER_SWITCH_CURRENT_A = 1.0
# Transformer impedance on its own rating, percent. GB grid and primary transformers are mostly 10-30%.
TX_Z_PERCENT = (3.0, 60.0)
RATED_U_BAND = (0.8, 1.2)  # winding rated voltage / nominal voltage of its node
# Highest fault level (kA) that common switchgear is made for, by nominal voltage up to and including (kV).
# A published value above this is more likely a modelling slip than a real fault level.
FAULT_KA_CEILING = ((15.0, 40.0), (72.5, 40.0), (145.0, 50.0), (float("inf"), 63.0))
SAME_NODE_TOLERANCE = 0.05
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
    breaker_id: str = ""  # names repeat between substations; ids don't

    @property
    def utilisation(self) -> float:
        return self.duty_ka / self.rating_ka


@dataclass
class HeadroomRow:
    demand_group: str
    season: str
    firm_mva: float
    max_load_mva: float
    forecast_load_mva: float | None = None   # from the earliest future model of the same area
    forecast_firm_mva: float | None = None
    forecast_date: str = ""

    @property
    def headroom_mva(self) -> float:
        return self.firm_mva - self.max_load_mva

    @property
    def forecast_headroom_mva(self) -> float | None:
        if self.forecast_load_mva is None:
            return None
        return (self.firm_mva if self.forecast_firm_mva is None else self.forecast_firm_mva) - self.forecast_load_mva


@dataclass
class TransformerRow:
    transformer: str
    substation: str
    windings: int
    hv_kv: float | None
    lv_kv: float | None
    rated_s_mva: float | None      # PowerTransformerEnd.ratedS as published
    limit_mva: float | None        # lowest forward operational limit on the HV winding
    limit_max_mva: float | None    # highest one, when there are several (seasons, cyclic ratings)
    z_percent: float | None        # impedance on limit_mva (on ratedS when there is no limit and it looks real); two windings only


@dataclass
class LineRow:
    line: str
    from_end: str                 # substation at each end, or the node's own name at a tee or pole
    to_end: str
    kv: float | None
    length_km: float | None
    r_ohm: float | None
    x_ohm: float | None
    spring_a: float | None
    summer_a: float | None
    autumn_a: float | None
    winter_a: float | None
    lowest_a: float | None        # lowest limit of any season, also when the seasons aren't named

    @property
    def lowest_mva(self) -> float | None:
        return math.sqrt(3) * self.kv * self.lowest_a / 1000 if self.kv and self.lowest_a else None


@dataclass
class FaultRow:
    node: str
    substation: str
    kv: float | None
    busbar: bool
    three_phase_ka: float | None
    peak_ka: float | None
    single_phase_ka: float | None
    x_over_r: float | None

    @property
    def three_phase_mva(self) -> float | None:
        if not self.three_phase_ka or not self.kv:
            return None
        return math.sqrt(3) * self.kv * self.three_phase_ka


@dataclass
class UsabilityRow:
    """How much of one kind of value can be used in a study as published."""
    what: str
    usable: int
    total: int
    note: str

    @property
    def share(self) -> float:
        return self.usable / self.total if self.total else 0.0


def _most_at(places) -> str:
    """'Boston (17), Kirton (9)': where a finding clusters, which usually points to its cause."""
    counts = Counter(p for p in places if p)
    return ", ".join(f"{name} ({n})" for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5])


def _ex(model: Model, ids, n=10, **extra):
    out = []
    for i in list(ids)[:n]:
        d = {"name": model.name(i), "class": model.classes.get(i, "")}
        d.update({k: v(i) if callable(v) else v for k, v in extra.items()})
        out.append(d)
    return out


def _breaker_ratings(a: dict[str, str]) -> tuple[float | None, float | None, float | None, float | None]:
    """(breaking 3-phase, making 3-phase, breaking 1-phase, making 1-phase) in kA.

    NGED publishes separate three- and single-phase capacities. The Ofgem profile also allows one
    breakingCapacity / makingCapacity, which is used for both. Plain CGMES gives that in amperes.
    """
    def ka(*names: str) -> float | None:
        for n in names:
            v = _float(a.get(n))
            if v:
                return v / 1000 if v > 1000 else v
        return None
    any_b, any_m = "ProtectedSwitch.breakingCapacity", "ProtectedSwitch.makingCapacity"
    return (ka("Breaker.shortCircuitBreakingCapacity3Phase", any_b), ka("Breaker.shortCircuitMakingCapacity3Phase", any_m),
            ka("Breaker.shortCircuitBreakingCapacity1Phase", any_b), ka("Breaker.shortCircuitMakingCapacity1Phase", any_m))


def _limits_by_equipment(model: Model) -> dict[tuple[str, str], list[tuple[float, str]]]:
    """Forward operational limits: (equipment id, terminal id or '') -> [(value, 'MVA' or 'A')].

    A limit either holds its own value or points to a series with one value per season. NGED shares
    each series between every item with the same ratings.
    """
    return {k: [(v, unit) for v, unit, _season in rows] for k, rows in _seasonal_limits(model).items()}


def _seasonal_limits(model: Model) -> dict[tuple[str, str], list[tuple[float, str, str]]]:
    """As _limits_by_equipment, with the season's name: 'spring', 'summer', ..., or '' for a single value."""
    out: dict[tuple[str, str], list[tuple[float, str, str]]] = defaultdict(list)
    for cls, unit in (("ApparentPowerLimit", "MVA"), ("CurrentLimit", "A")):
        seasons: dict[str, list[tuple[float, str]]] = defaultdict(list)
        for _k, a in model.of(f"{cls}DataPoint"):
            seasons[a.get(f"{cls}DataPoint.{cls}Series", "")].append(
                (_float(a.get(f"{cls}DataPoint.normalValue")) or _float(a.get(f"{cls}DataPoint.value")) or 0,
                 a.get("IdentifiedObject.name", "").strip().lower()))
        for _k, a in model.of(cls):
            own = _float(a.get(f"{cls}.normalValue")) or _float(a.get(f"{cls}.value"))
            values = [(v, s) for v, s in ([(own, "")] if own else seasons.get(a.get(f"{cls}.{cls}Series", ""), [])) if v > 0]
            kind = model.get(a.get("OperationalLimit.OperationalLimitType"))
            if not values or kind.get("OperationalLimitType.transformerReverseFlow") == "true":
                continue
            ls = model.get(a.get("OperationalLimit.OperationalLimitSet"))
            term = ls.get("OperationalLimitSet.Terminal", "")
            eq = model.get(term).get("Terminal.ConductingEquipment") or ls.get("OperationalLimitSet.Equipment")
            if eq:
                out[(eq, term)].extend((v, unit, s) for v, s in values)
    return out


# ---------------------------------------------------------------- references

_KEY_REFERENCES = ("Terminal.ConductingEquipment", "Terminal.ConnectivityNode", "Equipment.EquipmentContainer",
                   "ConductingEquipment.BaseVoltage", "VoltageLevel.BaseVoltage", "VoltageLevel.Substation",
                   "PowerTransformerEnd.PowerTransformer", "TransformerEnd.Terminal",
                   "ShortCircuitResultNode.ConnectivityNode")


def check_references(model: Model) -> list[Finding]:
    broken = [(oid, ref) for oid, a in model.attrs.items() for ref in _KEY_REFERENCES
              if (target := a.get(ref)) and target not in model.classes]
    if not broken:
        return []
    kinds = Counter(ref for _o, ref in broken)
    return [Finding("REF-001", ERROR, "References to objects that aren't in the model",
                    "The published files point at objects they don't contain, so parts of the network can't be connected up. "
                    "Check that every profile was downloaded. By reference: "
                    + ", ".join(f"{r} x{n:,}" for r, n in kinds.most_common(4)) + ".", len(broken),
                    [{"name": model.name(o), "class": model.classes.get(o, ""), "reference": r} for o, r in broken[:10]])]


# ---------------------------------------------------------------- topology

def check_topology(model: Model, topo: Topology) -> list[Finding]:
    out = []
    # A section that reaches a boundary point is supplied from the network next door, which isn't in this model
    boundary = {topo.section_of.get(a.get("BoundaryPoint.ConnectivityNode", "")) for _k, a in model.of("BoundaryPoint")}
    unfed = [s for s in topo.sections if not topo.infeeds.get(s)]
    dead = [s for s in unfed if s not in boundary]
    across = len(unfed) - len(dead)
    sizes = sorted((len(v) for v in topo.sections.values()), reverse=True)
    out.append(Finding("TOPO-000", INFO, "Network sections",
                       f"{len(topo.sections)} sections with normally open switches open "
                       f"({sum(topo.open_switches.values())} open switches). Largest sections: {sizes[:5]} nodes."
                       + (f" {across} supplied only across a boundary with another network." if across else ""),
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
    if topo.voltage_conflicts:
        out.append(Finding("TOPO-003", ERROR, "Nodes with equipment of different nominal voltages",
                           "Lines, switches and busbars meeting at one node must share a nominal voltage; only a "
                           "transformer can join two. Any study on these nodes will use the wrong base.",
                           len(topo.voltage_conflicts),
                           _ex(model, topo.voltage_conflicts, kV=lambda n: " / ".join(f"{u:g}" for u in topo.voltage_conflicts[n]))))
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
    limited = {eq for eq, _t in _limits_by_equipment(model)}
    lines = [k for k, _a in model.of("ACLineSegment")]
    unlimited = [k for k in lines if k not in limited]
    if unlimited:
        out.append(Finding("LINE-005", WARNING, "Line sections with no thermal rating",
                           f"{len(unlimited)} of {len(lines)} line sections have no current or apparent power limit, "
                           "so their loading can't be checked.", len(unlimited), _ex(model, unlimited)))
    if no_zero:
        out.append(Finding("LINE-004", WARNING, "Line sections with no zero-sequence impedance",
                           "Earth-fault levels can't be calculated without r0 and x0.", len(no_zero), _ex(model, no_zero)))
    return out


def line_table(model: Model, topo: Topology) -> list[LineRow]:
    amps: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for (eq, _term), values in _seasonal_limits(model).items():
        u = topo.node_voltage.get(next(iter(topo.nodes_of(eq)), ""))
        for v, unit, season in values:
            if unit == "A":
                amps[eq].append((v, season))
            elif u:
                amps[eq].append((1000 * v / (math.sqrt(3) * u), season))
    rows = []
    for k, a in model.of("ACLineSegment"):
        nodes = topo.nodes_of(k)
        ends = [model.name(topo.node_substation.get(n, n)) for n in nodes] + ["", ""]

        def lowest(season: str = "", limits=tuple(amps.get(k, ()))) -> float | None:
            return min((v for v, s in limits if not season or s in (season, "")), default=None)

        rows.append(LineRow(model.name(k), ends[0], ends[1], topo.node_voltage.get(nodes[0]) if nodes else None,
                            _float(a.get("Conductor.length")), _float(a.get("ACLineSegment.r")), _float(a.get("ACLineSegment.x")),
                            lowest("spring"), lowest("summer"), lowest("autumn"), lowest("winter"), lowest()))
    rows.sort(key=lambda r: (-(r.kv or 0), r.line))
    return rows


# ---------------------------------------------------------------- transformers

def _study_base(model: Model) -> tuple[str, int, int] | None:
    """(ratedS, how many windings have it, all windings) when nearly every winding shares one ratedS."""
    ends = list(model.of("PowerTransformerEnd"))
    rated = Counter(v for _k, a in ends if (v := a.get("PowerTransformerEnd.ratedS")))
    if len(ends) > 10 and rated:
        value, n = rated.most_common(1)[0]
        if n / len(ends) > 0.9:
            return value, n, len(ends)
    return None


def transformer_table(model: Model, topo: Topology) -> list[TransformerRow]:
    ends: dict[str, list[dict]] = defaultdict(list)
    for _k, a in model.of("PowerTransformerEnd"):
        ends[a.get("PowerTransformerEnd.PowerTransformer", "")].append(a)
    limits = _limits_by_equipment(model)
    rated_s_is_real = not _study_base(model)
    rows = []
    for t, _a in model.of("PowerTransformer"):
        es = sorted(ends.get(t, []), key=lambda e: (_float(e.get("TransformerEnd.endNumber")) or 9,
                                                    -(_float(e.get("PowerTransformerEnd.ratedU")) or 0)))
        volts = [u for e in es if (u := _float(e.get("PowerTransformerEnd.ratedU")))]
        rated = max((v for e in es if (v := _float(e.get("PowerTransformerEnd.ratedS")))), default=None)
        mva: list[float] = []
        # The HV winding carries the rating; fall back to the other windings, then to limits on the unit itself.
        for term, u in [(e.get("TransformerEnd.Terminal", ""), _float(e.get("PowerTransformerEnd.ratedU"))) for e in es] + [("", None)]:
            for v, unit in limits.get((t, term), []):
                if unit == "MVA":
                    mva.append(v)
                elif u:
                    mva.append(math.sqrt(3) * u * v / 1000)
            if mva:
                break
        base = min(mva) if mva else rated if rated_s_is_real else None
        z = None
        if len(es) == 2 and base and len(volts) == 2:
            # r and x may be given on either winding, each in ohms at that winding's own voltage
            r = sum((_float(e.get("PowerTransformerEnd.r")) or 0) / _float(e["PowerTransformerEnd.ratedU"]) ** 2 for e in es)
            x = sum((_float(e.get("PowerTransformerEnd.x")) or 0) / _float(e["PowerTransformerEnd.ratedU"]) ** 2 for e in es)
            z = 100 * base * math.hypot(r, x) or None
        rows.append(TransformerRow(model.name(t), substation_of(model, topo, t), len(es), max(volts, default=None),
                                   min(volts, default=None), rated, min(mva, default=None), max(mva, default=None), z))
    rows.sort(key=lambda r: (r.substation, r.transformer))
    return rows


def check_transformers(model: Model, topo: Topology, rows: list[TransformerRow]) -> list[Finding]:
    out = []
    ends = list(model.of("PowerTransformerEnd"))
    if base := _study_base(model):
        value, n, total = base
        out.append(Finding("TX-001", WARNING, "Almost every transformer has the same rated power",
                           f"{n} of {total} transformer windings have ratedS = {value} MVA. That is usually the "
                           "study's calculation base, not the nameplate rating, so percentage impedance worked out "
                           "from ratedS is wrong. "
                           + ("The transformer table uses the operational limits instead." if any(r.limit_mva for r in rows)
                              else "This model has no operational limits to use instead."), n))
    missing = [k for k, a in ends if not _float(a.get("PowerTransformerEnd.ratedU")) or _float(a.get("PowerTransformerEnd.x")) is None]
    if missing:
        out.append(Finding("TX-002", ERROR, "Transformer windings missing rated voltage or reactance",
                           "Without these the transformer impedance is unknown.", len(missing), _ex(model, missing)))
    differ = [r for r in rows if r.limit_mva and r.rated_s_mva and not (r.limit_mva * 0.95 <= r.rated_s_mva <= r.limit_max_mva * 1.05)]
    if differ:
        out.append(Finding("TX-003", INFO, "Transformers whose ratedS differs from their operational limits",
                           f"{len(differ)} of {len(rows)} transformers. The operational limits are normally the usable rating, "
                           "so they are used for the ratings and percentage impedances in this report.", len(differ),
                           [{"transformer": r.transformer, "substation": r.substation, "ratedS_MVA": r.rated_s_mva,
                             "limit_MVA": round(r.limit_mva, 2)} for r in differ[:10]]))
    # 33/33 kV units and the like are voltage regulators, whose impedance is normally well under 1%
    odd = [r for r in rows if r.z_percent and r.limit_mva and r.hv_kv > 1.05 * r.lv_kv and not (TX_Z_PERCENT[0] <= r.z_percent <= TX_Z_PERCENT[1])]
    if odd:
        out.append(Finding("TX-004", WARNING, "Transformer impedance outside the usual range",
                           f"Impedance on the transformer's own rating is outside {TX_Z_PERCENT[0]:g}-{TX_Z_PERCENT[1]:g}%. "
                           "Usually an impedance on the wrong base, or a rating that isn't the transformer's.", len(odd),
                           [{"transformer": r.transformer, "substation": r.substation, "limit_MVA": round(r.limit_mva, 2),
                             "z_percent": round(r.z_percent, 1)} for r in odd[:10]]))
    wrong_u = []
    for k, a in ends:
        u = _float(a.get("PowerTransformerEnd.ratedU"))
        un = topo.node_voltage.get(model.get(a.get("TransformerEnd.Terminal")).get("Terminal.ConnectivityNode", ""))
        if u and un and not (RATED_U_BAND[0] <= u / un <= RATED_U_BAND[1]):
            wrong_u.append((k, u, un))
    if wrong_u:
        out.append(Finding("TX-005", ERROR, "Transformer windings connected at the wrong voltage",
                           "The winding's rated voltage is more than 20% away from the nominal voltage of the node it is "
                           "connected to, which suggests swapped windings or a wrong connection.", len(wrong_u),
                           [{"name": model.name(k), "ratedU_kV": u, "node_kV": un} for k, u, un in wrong_u[:10]]))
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
        b, m, _b1, _m1 = _breaker_ratings(a)
        if b and m and not (MAKE_BREAK_RATIO[0] <= m / b <= MAKE_BREAK_RATIO[1]):
            odd.append(k)
    if odd:
        combos = Counter(_breaker_ratings(model.get(k))[:2] for k in odd)
        # One making rating on breakers of several breaking ratings looks like a value filled in by default
        making = Counter(_breaker_ratings(model.get(k))[1] for k in odd)
        value, n_same = making.most_common(1)[0]
        shared = len({b for b, m in combos if m == value})
        default = (f" {n_same:,} of them have the same making rating, {value:g} kA, across {shared} different breaking ratings, "
                   "which suggests a default value." if shared >= 3 and n_same > len(odd) / 2 else "")
        out.append(Finding("SW-002", WARNING, "Breaker making rating doesn't match its breaking rating",
                           "Making capacity is normally 2.5 times the breaking capacity (IEC 62271-100; 2.6-2.7 for "
                           "60 Hz or high X/R). Most common (breaking kA, making kA) pairs: "
                           + ", ".join(f"{b:g}/{m:g} x{n}" for (b, m), n in combos.most_common(4)) + "." + default + " Making duty for "
                           "these breakers is reported but marked as based on a suspect rating.",
                           len(odd), _ex(model, odd, n=5)))
    if model.has_profile("shortCircuit"):
        unrated = [k for k, a in model.of("Breaker") if not _breaker_ratings(a)[0]]
        if unrated:
            out.append(Finding("SW-003", WARNING, "Breakers with no short-circuit rating",
                               "Switchgear duty can't be assessed for these.", len(unrated), _ex(model, unrated)))
    return out


# ---------------------------------------------------------------- fault levels

def _results_by_node(model: Model) -> dict[str, dict[str, dict]]:
    """Published fault results: node id -> fault kind -> attributes."""
    res: dict[str, dict[str, dict]] = defaultdict(dict)
    for cls in ("ShortCircuitResultNode", "StateShortCircuitResult"):
        for _k, a in model.of(cls):
            kind = a.get("ShortCircuitResult.faultKind", "").split("#")[-1].split(".")[-1]
            node = (a.get("ShortCircuitResultNode.ConnectivityNode")
                    or model.get(a.get("StateShortCircuitResult.Terminal")).get("Terminal.ConnectivityNode"))
            if not node or not kind:
                continue
            # More than one result for a node (several running arrangements): keep the most onerous.
            old, new = res[node].get(kind), _float(a.get("ShortCircuitResult.symmetricalBreakingCurrent")) or 0
            if old is None or new > (_float(old.get("ShortCircuitResult.symmetricalBreakingCurrent")) or 0):
                res[node][kind] = a
    return res


def fault_table(model: Model, topo: Topology) -> list[FaultRow]:
    busbars = {n for k, _a in model.of("BusbarSection") for n in topo.nodes_of(k)}
    rows = []
    for node, kinds in _results_by_node(model).items():
        a3, a1 = kinds.get("threePhase", {}), kinds.get("singlePhase", {})
        r, x = _float(a3.get("ShortCircuitResultNode.systemR")), _float(a3.get("ShortCircuitResultNode.systemX"))
        sub = topo.node_substation.get(node)
        rows.append(FaultRow(model.name(node), model.name(sub) if sub else "", topo.node_voltage.get(node), node in busbars,
                             _float(a3.get("ShortCircuitResult.symmetricalBreakingCurrent")),
                             _float(a3.get("ShortCircuitResult.peakCurrent")),
                             _float(a1.get("ShortCircuitResult.symmetricalBreakingCurrent")), x / r if r and x else None))
    rows.sort(key=lambda r: (-(r.kv or 0), -(r.three_phase_ka or 0)))
    return rows


def check_fault_results(model: Model, topo: Topology, rows: list[FaultRow]) -> list[Finding]:
    res = _results_by_node(model)
    if not res:
        return []
    out = []
    ratios, bad = [], []

    def place(node: str) -> str:
        return model.name(topo.node_substation.get(node))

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
        bad.sort(key=lambda b: -max(b[1] - 1, abs(b[2] - 1)))
        out.append(Finding("FL-001", WARNING, "Fault results that don't match their own source impedance",
                           "Breaking current above the IEC 60909 initial current, or peak current more than 10-20% away "
                           "from the IEC peak-factor estimate."
                           + (f" Most are at: {places}." if (places := _most_at(place(n) for n, _rb, _rp in bad)) else ""), len(bad),
                           [{"name": model.name(n), "substation": place(n), "breaking_over_initial": rb, "peak_ratio": rp} for n, rb, rp in bad[:10]]))
    busbar_nodes = {n for k, _a in model.of("BusbarSection") for n in topo.nodes_of(k)}
    missing = sorted(busbar_nodes - set(res))
    if missing:
        out.append(Finding("FL-002", WARNING, "Busbars with no published fault level",
                           "These busbar nodes have no short-circuit result.", len(missing), _ex(model, missing)))
    high = [r for r in rows if r.kv and r.three_phase_ka and r.three_phase_ka > next(c for u, c in FAULT_KA_CEILING if r.kv <= u)]
    if high:
        out.append(Finding("FL-003", WARNING, "Fault levels higher than switchgear is normally made for",
                           "Real networks are designed to stay within switchgear ratings, so these are more likely a modelling "
                           "slip, such as a missing impedance, than a true fault level.", len(high),
                           [{"node": r.node, "substation": r.substation, "kV": r.kv, "fault_kA": r.three_phase_ka} for r in high[:10]]))
    uneven = []
    for sw, n1, n2 in topo.closed_switches:
        i1, i2 = (_float(res.get(n, {}).get("threePhase", {}).get("ShortCircuitResult.symmetricalBreakingCurrent")) for n in (n1, n2))
        if i1 and i2 and abs(i1 - i2) > SAME_NODE_TOLERANCE * max(i1, i2):
            uneven.append((sw, i1, i2))
    if uneven:
        out.append(Finding("FL-004", INFO, "Different fault levels on the two sides of a closed switch",
                           "A closed switch has almost no impedance, so both sides should have the same fault level. A difference "
                           "above 5% suggests the results came from a different running arrangement than the model shows.",
                           len(uneven), [{"switch": model.name(k), "side_1_kA": a, "side_2_kA": b} for k, a, b in uneven[:10]]))
    return out


def _make_break_suspect(breaking: float | None, making: float | None) -> bool:
    return bool(breaking and making and not (MAKE_BREAK_RATIO[0] <= making / breaking <= MAKE_BREAK_RATIO[1]))


def switchgear_duty(model: Model, topo: Topology) -> list[DutyRow]:
    """Worst published fault duty at each breaker's terminals against its recorded ratings."""
    res = _results_by_node(model)
    if not res:
        return []
    rows = []
    for k, a in model.of("Breaker"):
        b3, m3, b1, m1 = _breaker_ratings(a)
        substation, suspect = substation_of(model, topo, k), _make_break_suspect(b3, m3)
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
                    row = DutyRow(model.name(k), substation, model.name(node), topo.node_voltage.get(node),
                                  kind, quantity, v, rating, quantity == "making" and (suspect or _make_break_suspect(rating_b, rating_m)), k)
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
            subs = {r.substation: r for r in reversed(attn)}  # the worst breaker at each, as rows are worst first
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
                                for r in sorted(subs.values(), key=lambda r: -r.utilisation)[:10]]))
    return out


# ---------------------------------------------------------------- demand capacity

def _seasonal(model: Model) -> tuple[dict, dict]:
    """(firm capacity, maximum load) as {(group id, season): value}.

    NGED uses DemandGroup / MaxNonCoincidentLoad; the 2024 Ofgem profile uses BusbarGroup / MaximumLoading.
    Values are winter and summer, or one for the whole year. Both are MVA, so the power factor published
    beside the load must not be applied to it.
    """
    firm, load = {}, {}
    seasons = ("Winter", "Summer", "")
    for _k, a in model.of("FirmCapacity"):
        g = a.get("FirmCapacity.DemandGroup") or a.get("FirmCapacity.BusbarGroup")
        for season in seasons:
            if g and (v := _float(a.get("FirmCapacity.firmCapacity" + season))) is not None:
                firm[g, season or "Annual"] = v
    for cls in ("MaxNonCoincidentLoad", "MaximumLoading"):
        for _k, a in model.of(cls):
            g = a.get(f"{cls}.DemandGroup") or a.get(f"{cls}.BusbarGroup")
            for season in seasons:
                if g and (v := _float(a.get(f"{cls}.maxLoading{season}"))) is not None:
                    key = (g, season or "Annual")
                    load[key] = max(v, load.get(key, v))
    return firm, load


def demand_headroom(model: Model, forecast: Model | None = None) -> list[HeadroomRow]:
    """Firm capacity against maximum load for each demand group, with the next forecast year if given."""
    firm, load = _seasonal(model)
    f_firm, f_load = _seasonal(forecast) if forecast else ({}, {})
    rows = [HeadroomRow(model.name(g), season.lower(), firm[g, season], v, f_load.get((g, season)), f_firm.get((g, season)),
                        forecast.scenario_time[:10] if forecast and (g, season) in f_load else "")
            for (g, season), v in load.items() if (g, season) in firm]
    rows.sort(key=lambda r: (r.headroom_mva, r.demand_group))
    return rows


def check_capacity(rows: list[HeadroomRow]) -> list[Finding]:
    out = []
    over = [r for r in rows if r.headroom_mva < 0]
    if over:
        out.append(Finding("CAP-001", WARNING, "Demand groups loaded above firm capacity",
                           "The published maximum load is higher than the firm capacity (the capacity left after the worst "
                           "single outage). Usually managed operationally or by planned reinforcement; worth asking about "
                           "before planning a new demand connection here. Counted per season.", len(over),
                           [{"demand_group": r.demand_group, "season": r.season, "firm_MVA": r.firm_mva,
                             "max_load_MVA": r.max_load_mva, "headroom_MVA": round(r.headroom_mva, 2)} for r in over[:10]]))
    soon = sorted((r for r in rows if r.headroom_mva >= 0 and (r.forecast_headroom_mva or 0) < 0), key=lambda r: r.forecast_headroom_mva)
    if soon:
        out.append(Finding("CAP-002", WARNING, "Demand groups forecast to go above firm capacity",
                           f"Within firm capacity today, but not in the operator's {soon[0].forecast_date} model.", len(soon),
                           [{"demand_group": r.demand_group, "season": r.season, "headroom_now_MVA": round(r.headroom_mva, 2),
                             "headroom_forecast_MVA": round(r.forecast_headroom_mva, 2), "date": r.forecast_date} for r in soon[:10]]))
    return out


# ---------------------------------------------------------------- usability

def usability(model: Model, transformers: list[TransformerRow]) -> list[UsabilityRow]:
    """How much of each kind of value is there and believable. Groups with nothing published are left out."""
    lines = [a for _k, a in model.of("ACLineSegment")]
    limited = {eq for eq, _t in _limits_by_equipment(model)}
    breakers = [a for _k, a in model.of("Breaker")]
    ratings = [_breaker_ratings(a) for a in breakers]
    firm, load = _seasonal(model)
    firm_groups, load_groups = {g for g, _s in firm}, {g for g, _s in load}
    busbars = {t.get("Terminal.ConnectivityNode") for _k, t in model.of("Terminal")
               if model.classes.get(t.get("Terminal.ConductingEquipment", "")) == "BusbarSection"} - {None}
    results = _results_by_node(model)

    def line_ok(a: dict) -> bool:
        r, x = _float(a.get("ACLineSegment.r")), _float(a.get("ACLineSegment.x"))
        return r is not None and r >= 0 and x is not None and x > 0

    # An operator can leave a whole profile out: NGED's future models have no switchgear ratings, fault
    # levels or firm capacity. That is a gap in what was published, not values that can't be used.
    has_ratings, has_demand = any(r[0] or r[1] for r in ratings), bool(firm_groups and load_groups)
    rows = [
        UsabilityRow("Line impedance", sum(map(line_ok, lines)), len(lines), "r and x present and physical"),
        UsabilityRow("Line thermal rating", sum(k in limited for k in model.ids("ACLineSegment")), len(lines), "at least one operational limit"),
        UsabilityRow("Transformer rating", sum(t.limit_mva is not None for t in transformers), len(transformers), "from operational limits, not ratedS"),
        UsabilityRow("Breaker continuous rating", sum((_float(a.get("Switch.ratedCurrent")) or 0) > PLACEHOLDER_SWITCH_CURRENT_A for a in breakers),
                     len(breakers), "above the 1 A placeholder"),
        UsabilityRow("Breaker breaking rating", sum(r[0] is not None for r in ratings), len(breakers) if has_ratings else 0, "present"),
        UsabilityRow("Breaker making rating", sum(bool(r[1]) and not _make_break_suspect(r[0], r[1]) for r in ratings),
                     len(breakers) if has_ratings else 0, "present and about 2.5 x breaking"),
        UsabilityRow("Busbar fault level", sum(n in results for n in busbars), len(busbars) if results else 0, "a published result at the busbar"),
        UsabilityRow("Demand group headroom", len(firm_groups & load_groups), len(firm_groups | load_groups) if has_demand else 0, "both firm capacity and maximum load"),
    ]
    return [r for r in rows if r.total]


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


@dataclass
class Result:
    """Everything ltds-check worked out for one model."""
    summary: dict
    findings: list[Finding]
    duty: list[DutyRow]
    headroom: list[HeadroomRow]
    transformers: list[TransformerRow] = field(default_factory=list)
    faults: list[FaultRow] = field(default_factory=list)
    usability: list[UsabilityRow] = field(default_factory=list)
    lines: list[LineRow] = field(default_factory=list)
    changes: "object | None" = None   # compare.Changes against the existing model, for future models


def check_model(model: Model, topo: Topology | None = None, forecast: Model | None = None) -> Result:
    """Run every check on one model. `forecast` adds the next forecast year to the demand headroom."""
    topo = topo or build(model)
    duty, headroom = switchgear_duty(model, topo), demand_headroom(model, forecast)
    transformers, faults = transformer_table(model, topo), fault_table(model, topo)
    findings = (check_references(model) + check_topology(model, topo) + check_lines(model)
                + check_transformers(model, topo, transformers) + check_switchgear(model)
                + check_fault_results(model, topo, faults) + check_duty(duty) + check_capacity(headroom))
    findings.sort(key=lambda f: (_ORDER[f.severity], f.code))
    return Result(summary(model), findings, duty, headroom, transformers, faults, usability(model, transformers),
                  line_table(model, topo))


def run_all(model: Model, topo: Topology | None = None):
    """Run every check on one model. Returns (summary, findings, switchgear duty rows, demand headroom rows)."""
    r = check_model(model, topo)
    return r.summary, r.findings, r.duty, r.headroom


def run_models(models: list[Model]) -> list[Result]:
    """Check several models together, matching each area's existing network with its future ones."""
    from .compare import compare
    results = []
    for m in models:
        same_area = [o for o in models if o.licence_area == m.licence_area and o is not m]
        if m.kind == "existing":
            future = sorted((o for o in same_area if o.kind != "existing" and o.scenario_time > m.scenario_time and _seasonal(o)[1]),
                            key=lambda o: o.scenario_time)
            results.append(check_model(m, forecast=future[0] if future else None))
        else:
            now = [o for o in same_area if o.kind == "existing"]
            r = check_model(m)
            r.changes = compare(max(now, key=lambda o: o.scenario_time), m) if now else None
            results.append(r)
    return results


def side_by_side(results: list[Result]) -> tuple[list[str], list[tuple[str, list[float | None], bool]]]:
    """Compare areas: (area names, [(measure, value per area, is it a share?)]). Existing networks only; empty for fewer than two."""
    areas = [r for r in results if r.summary["kind"] == "existing"]
    if len(areas) < 2:
        return [], []

    def count(code: str, r: Result) -> int:
        return sum(f.count for f in r.findings if f.code == code)

    def duty(r: Result, at: float) -> float | None:
        ids = {d.breaker_id for d in r.duty if d.quantity == "breaking"}
        return len({d.breaker_id for d in r.duty if d.quantity == "breaking" and d.utilisation >= at}) / len(ids) if ids else None

    def over_firm(r: Result) -> float | None:
        groups = {h.demand_group for h in r.headroom}
        return len({h.demand_group for h in r.headroom if h.headroom_mva < 0}) / len(groups) if groups else None

    rows: list[tuple[str, list[float | None], bool]] = [
        ("Nodes", [r.summary["nodes"] for r in areas], False),
        ("Transformers", [r.summary["transformers"] for r in areas], False),
        ("Breakers", [r.summary["breakers"] for r in areas], False),
        ("Demand groups", [r.summary["demand_groups"] for r in areas], False),
        (f"Breakers at {DUTY_ATTENTION:.0%} or more of breaking rating", [duty(r, DUTY_ATTENTION) for r in areas], True),
        ("Breakers at 100% or more of breaking rating", [duty(r, 1) for r in areas], True),
        ("Demand groups above firm capacity", [over_firm(r) for r in areas], True),
        ("Fault results that don't match their source impedance", [count("FL-001", r) / len(r.faults) if r.faults else None for r in areas], True),
    ]
    kinds = list(dict.fromkeys(u.what for r in areas for u in r.usability))
    rows += [(f"Usable: {k[0].lower() + k[1:]}", [next((u.share for u in r.usability if u.what == k), None) for r in areas], True) for k in kinds]
    names = [r.summary["licence_area"] or r.summary["model"] for r in areas]
    return (names if len(set(names)) == len(names) else [r.summary["model"] for r in areas]), rows


__all__ = ["Finding", "DutyRow", "HeadroomRow", "TransformerRow", "LineRow", "FaultRow", "UsabilityRow", "Result", "check_model",
           "run_all", "run_models", "side_by_side", "switchgear_duty", "demand_headroom", "transformer_table",
           "line_table", "fault_table", "base_voltages"]
