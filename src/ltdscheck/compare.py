"""What changes between an area's existing network and one of its future models."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .checks import _breaker_ratings, _float, _limits_by_equipment, _results_by_node
from .model import Model
from .topology import build

COMPARED = ("Substation", "PowerTransformer", "ACLineSegment", "Breaker", "BusbarSection", "DemandGroup", "BusbarGroup")
FAULT_CHANGE = 0.05
RATING_CHANGE = 0.005  # ignore rounding


@dataclass
class Changes:
    against: str
    added: dict[str, list[str]] = field(default_factory=dict)      # class -> names
    removed: dict[str, list[str]] = field(default_factory=dict)
    renewed: dict[str, int] = field(default_factory=dict)          # class -> items with the same name but a new id
    ratings: list[dict] = field(default_factory=list)              # items whose rating changes
    fault_levels: list[dict] = field(default_factory=list)         # busbars whose fault level moves by 5% or more


def match(now: Model, future: Model, cls: str) -> tuple[dict[str, str], set[str], set[str]]:
    """Pair up one class: ({id now: id in future}, ids removed, ids added).

    Ids are meant to be permanent, but some items come back under a new one, for example when equipment is
    replaced or a boundary is modelled again. Those are paired by name, if only one item on each side has it.
    """
    a, b = set(now.ids(cls)), set(future.ids(cls))
    pairs = {i: i for i in a & b}
    removed, added = a - b, b - a
    old, new = Counter(map(now.name, removed)), Counter(map(future.name, added))
    by_name = {future.name(i): i for i in added}
    for i in sorted(removed):
        name = now.name(i)
        if name != i and old[name] == new[name] == 1:
            pairs[i] = by_name[name]
    return pairs, removed - pairs.keys(), added - set(pairs.values())


def _ratings(model: Model) -> dict[str, dict[str, float]]:
    """class -> {id: rating}: lowest seasonal limit for transformers (MVA) and lines (A), breaking rating for breakers (kA)."""
    out: dict[str, dict[str, float]] = {"PowerTransformer": {}, "ACLineSegment": {}, "Breaker": {}}
    units = {"PowerTransformer": "MVA", "ACLineSegment": "A"}
    for (eq, _term), values in _limits_by_equipment(model).items():
        cls = model.classes.get(eq, "")
        found = [v for v, unit in values if unit == units.get(cls)]
        if found:
            # A three-winding transformer has a limit on each winding; the largest is the high-voltage one
            pick = max if cls == "PowerTransformer" else min
            out[cls][eq] = pick(min(found), out[cls].get(eq, min(found)))
    for k, a in model.of("Breaker"):
        if (b := _breaker_ratings(a)[0]):
            out["Breaker"][k] = b
    return out


def compare(now: Model, future: Model) -> Changes | None:
    """Returns None when the future model isn't a full network model."""
    if future.count("ConnectivityNode") < 0.5 * max(1, now.count("ConnectivityNode")):
        return None
    out = Changes(against=now.label)
    before, after = _ratings(now), _ratings(future)
    for cls in COMPARED:
        pairs, removed, added = match(now, future, cls)
        if added:
            out.added[cls] = sorted(map(future.name, added))
        if removed:
            out.removed[cls] = sorted(map(now.name, removed))
        if renewed := sum(i != j for i, j in pairs.items()):
            out.renewed[cls] = renewed
        for i, j in pairs.items():
            r0, r1 = before.get(cls, {}).get(i), after.get(cls, {}).get(j)
            if r0 and r1 and abs(r1 - r0) > RATING_CHANGE * r0:
                out.ratings.append({"name": now.name(i), "class": cls, "unit": {"PowerTransformer": "MVA", "ACLineSegment": "A"}.get(cls, "kA"),
                                    "now": r0, "future": r1, "change": round(r1 / r0 - 1, 4), "new_id": i != j})
    out.ratings.sort(key=lambda r: (COMPARED.index(r["class"]), -abs(r["change"]), r["name"]))

    before, after = _results_by_node(now), _results_by_node(future)
    if before and after:
        topo = build(now)
        busbars = {n for b in now.ids("BusbarSection") for n in topo.nodes_of(b)}
        key = "ShortCircuitResult.symmetricalBreakingCurrent"
        for node, node_later in match(now, future, "ConnectivityNode")[0].items():
            if node not in busbars or node not in before or node_later not in after:
                continue
            i0, i1 = _float(before[node].get("threePhase", {}).get(key)), _float(after[node_later].get("threePhase", {}).get(key))
            if i0 and i1 and abs(i1 - i0) >= FAULT_CHANGE * i0:
                out.fault_levels.append({"node": now.name(node), "kV": topo.node_voltage.get(node),
                                         "now_kA": i0, "future_kA": i1, "change": round(i1 / i0 - 1, 4)})
        out.fault_levels.sort(key=lambda r: (-abs(r["change"]), r["node"]))
    return out
