"""Normal-state topology: which connectivity nodes are joined, with normally open switches open."""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field

from .model import Model

SWITCH_CLASSES = {"Breaker", "Disconnector", "LoadBreakSwitch", "Switch", "Fuse", "Jumper", "Recloser", "Sectionaliser"}
BRANCH_CLASSES = {"ACLineSegment", "SeriesCompensator", "EquivalentBranch", "WireSegment"}
INFEED_CLASSES = {"EquivalentInjection", "ExternalNetworkInjection", "EnergySource"}
# Stand-ins for a network that isn't modelled. They may join different voltages, so they can't say what a node's voltage is.
EQUIVALENT_CLASSES = {"EquivalentBranch"}
MAX_SWITCH_HOPS = 8  # how far to look through switches for the substation a breaker belongs to


@dataclass
class Topology:
    terminals: dict[str, list[tuple[int, str | None]]]  # equipment id -> [(sequence, node id)]
    node_voltage: dict[str, float]                      # node id -> nominal kV
    section_of: dict[str, str]                          # node id -> section id
    sections: dict[str, set[str]]                       # section id -> node ids
    infeeds: dict[str, list[str]]                       # section id -> infeed equipment ids
    open_switches: dict[str, int] = field(default_factory=dict)
    short_connections: list[str] = field(default_factory=list)  # branches/switches with < 2 connected terminals
    voltage_conflicts: dict[str, list[float]] = field(default_factory=dict)  # node id -> different nominal kV claimed for it
    node_substation: dict[str, str] = field(default_factory=dict)            # node id -> substation id
    switch_links: dict[str, set[str]] = field(default_factory=dict)          # node id -> nodes one switch away
    closed_switches: list[tuple[str, str, str]] = field(default_factory=list)  # (switch id, node, node)

    def nodes_of(self, equipment: str) -> list[str]:
        return [n for _s, n in self.terminals.get(equipment, []) if n]


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> None:
        self.parent[self.find(a)] = self.find(b)


def _float(value: str | None) -> float | None:
    """A finite number, or None. 'NaN' and 'INF' count as missing: no check can use them."""
    try:
        v = float(value) if value not in (None, "") else None
    except ValueError:
        return None
    return v if v is not None and math.isfinite(v) else None


def container_substation(model: Model, container: str | None) -> str | None:
    """Substation id that an equipment container belongs to (bay -> voltage level -> substation)."""
    for _ in range(4):
        cls, a = model.classes.get(container or ""), model.get(container)
        if cls == "Substation":
            return container
        container = a.get("VoltageLevel.Substation") or a.get("Bay.VoltageLevel") or a.get("Bay.Substation")
        if not container:
            return None
    return None


def substation_of(model: Model, topo: "Topology", equipment: str) -> str:
    """Name of the substation an item belongs to.

    Operators often put circuit breakers in a Line container, which has no substation, so when the
    container doesn't say, look at the breaker's nodes and then outwards through other switches.
    """
    container = model.get(equipment).get("Equipment.EquipmentContainer")
    sub = container_substation(model, container)
    if not sub:
        seen, ring = set(), topo.nodes_of(equipment)
        for _ in range(MAX_SWITCH_HOPS + 1):
            hits = sorted(topo.node_substation[n] for n in ring if n in topo.node_substation)
            if hits:
                sub = hits[0]
                break
            seen.update(ring)
            ring = sorted({m for n in ring for m in topo.switch_links.get(n, ())} - seen)
    return model.name(sub or container)


def base_voltages(model: Model) -> tuple[dict[str, float], dict[str, float]]:
    """Return (BaseVoltage id -> kV, VoltageLevel id -> kV)."""
    bv = {k: v for k, a in model.of("BaseVoltage") if (v := _float(a.get("BaseVoltage.nominalVoltage"))) is not None}
    vl = {k: bv[a["VoltageLevel.BaseVoltage"]] for k, a in model.of("VoltageLevel") if a.get("VoltageLevel.BaseVoltage") in bv}
    return bv, vl


def build(model: Model) -> Topology:
    terminals: dict[str, list[tuple[int, str | None]]] = defaultdict(list)
    for _tid, a in model.of("Terminal"):
        eq = a.get("Terminal.ConductingEquipment")
        if eq:
            seq = int(_float(a.get("ACDCTerminal.sequenceNumber")) or 1)
            terminals[eq].append((seq, a.get("Terminal.ConnectivityNode")))
    for v in terminals.values():
        v.sort(key=lambda t: t[0])

    bv, vl = base_voltages(model)
    node_voltage: dict[str, float] = {}
    claimed: dict[str, set[float]] = defaultdict(set)
    for eq, ts in terminals.items():
        if model.classes.get(eq) == "PowerTransformer" or model.classes.get(eq) in EQUIVALENT_CLASSES:
            continue  # joins two voltages, so it can't say which one a node has
        a = model.get(eq)
        u = bv.get(a.get("ConductingEquipment.BaseVoltage", "")) or vl.get(a.get("Equipment.EquipmentContainer", ""))
        if u:
            for _s, n in ts:
                if n:
                    node_voltage.setdefault(n, u)
                    claimed[n].add(u)
    for nid, a in model.of("ConnectivityNode"):
        u = vl.get(a.get("ConnectivityNode.ConnectivityNodeContainer", ""))
        if u:
            node_voltage.setdefault(nid, u)
            claimed[nid].add(u)
    conflicts = {n: sorted(us) for n, us in claimed.items() if max(us) > 1.05 * min(us)}

    # Which substation each node is in: from its own container, else from equipment connected to it.
    node_substation: dict[str, str] = {}
    for nid, a in model.of("ConnectivityNode"):
        sub = container_substation(model, a.get("ConnectivityNode.ConnectivityNodeContainer"))
        if sub:
            node_substation[nid] = sub
    for eq, ts in terminals.items():
        if model.classes.get(eq) in BRANCH_CLASSES:
            continue
        sub = container_substation(model, model.get(eq).get("Equipment.EquipmentContainer"))
        if sub:
            for _s, n in ts:
                if n:
                    node_substation.setdefault(n, sub)

    uf = _UnionFind()
    for nid, _a in model.of("ConnectivityNode"):
        uf.find(nid)

    # Transformers join their winding nodes (electrically coupled through the transformer).
    windings: dict[str, list[str]] = defaultdict(list)
    for _eid, a in model.of("PowerTransformerEnd"):
        t = model.get(a.get("TransformerEnd.Terminal")).get("Terminal.ConnectivityNode")
        if t:
            windings[a.get("PowerTransformerEnd.PowerTransformer", "")].append(t)
    for nodes in windings.values():
        for n in nodes[1:]:
            uf.union(nodes[0], n)

    open_switches: dict[str, int] = defaultdict(int)
    short: list[str] = []
    links: dict[str, set[str]] = defaultdict(set)
    closed: list[tuple[str, str, str]] = []
    for eq, ts in terminals.items():
        cls = model.classes.get(eq)
        if cls not in SWITCH_CLASSES and cls not in BRANCH_CLASSES:
            continue
        nodes = [n for _s, n in ts if n]
        if len(nodes) < 2:
            short.append(eq)
        elif cls in SWITCH_CLASSES:
            links[nodes[0]].add(nodes[1])
            links[nodes[1]].add(nodes[0])
        if cls in SWITCH_CLASSES and model.get(eq).get("Switch.normalOpen") == "true":
            open_switches[cls] += 1
            continue
        if cls in SWITCH_CLASSES and len(nodes) == 2:
            closed.append((eq, nodes[0], nodes[1]))
        for n in nodes[1:]:
            uf.union(nodes[0], n)

    section_of = {n: uf.find(n) for n in list(uf.parent)}
    sections: dict[str, set[str]] = defaultdict(set)
    for n, s in section_of.items():
        sections[s].add(n)
    infeeds: dict[str, list[str]] = defaultdict(list)
    for eq, ts in terminals.items():
        if model.classes.get(eq) in INFEED_CLASSES:
            for _s, n in ts:
                if n:
                    infeeds[section_of[n]].append(eq)
    return Topology(dict(terminals), node_voltage, section_of, dict(sections), dict(infeeds),
                    dict(open_switches), short, conflicts, node_substation, dict(links), closed)

