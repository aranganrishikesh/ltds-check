"""What changes between an area's existing network and one of its future models."""
from __future__ import annotations

from dataclasses import dataclass, field

from .checks import _float, _results_by_node
from .model import Model
from .topology import build

COMPARED = ("Substation", "PowerTransformer", "ACLineSegment", "Breaker", "BusbarSection", "DemandGroup", "BusbarGroup")
FAULT_CHANGE = 0.05


@dataclass
class Changes:
    against: str
    added: dict[str, list[str]] = field(default_factory=dict)      # class -> names
    removed: dict[str, list[str]] = field(default_factory=dict)
    fault_levels: list[dict] = field(default_factory=list)         # busbars whose fault level moves by 5% or more


def compare(now: Model, future: Model) -> Changes | None:
    """Match objects by id. Returns None when the future model isn't a full network model."""
    if future.count("ConnectivityNode") < 0.5 * max(1, now.count("ConnectivityNode")):
        return None
    out = Changes(against=now.label)
    for cls in COMPARED:
        a, b = set(now.ids(cls)), set(future.ids(cls))
        if b - a:
            out.added[cls] = sorted(future.name(i) for i in b - a)
        if a - b:
            out.removed[cls] = sorted(now.name(i) for i in a - b)

    before, after = _results_by_node(now), _results_by_node(future)
    topo = build(now)
    busbars = {n for b in now.ids("BusbarSection") for n in topo.nodes_of(b)}
    key = "ShortCircuitResult.symmetricalBreakingCurrent"
    for node in busbars & before.keys() & after.keys():
        i0, i1 = (_float(r[node].get("threePhase", {}).get(key)) for r in (before, after))
        if i0 and i1 and abs(i1 - i0) >= FAULT_CHANGE * i0:
            out.fault_levels.append({"node": now.name(node),
                                     "kV": topo.node_voltage.get(node),
                                     "now_kA": i0, "future_kA": i1, "change": round(i1 / i0 - 1, 4)})
    out.fault_levels.sort(key=lambda r: (-abs(r["change"]), r["node"]))
    return out
