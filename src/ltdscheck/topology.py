"""Normal-state topology: which connectivity nodes are joined, with normally open switches open."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .model import Model

SWITCH_CLASSES = {"Breaker", "Disconnector", "LoadBreakSwitch", "Switch", "Fuse", "Jumper", "Recloser", "Sectionaliser"}
BRANCH_CLASSES = {"ACLineSegment", "SeriesCompensator", "EquivalentBranch", "WireSegment"}
INFEED_CLASSES = {"EquivalentInjection", "ExternalNetworkInjection"}


@dataclass
class Topology:
    terminals: dict[str, list[tuple[int, str | None]]]  # equipment id -> [(sequence, node id)]
    node_voltage: dict[str, float]                      # node id -> nominal kV
    section_of: dict[str, str]                          # node id -> section id
    sections: dict[str, set[str]]                       # section id -> node ids
    infeeds: dict[str, list[str]]                       # section id -> infeed equipment ids
    open_switches: dict[str, int] = field(default_factory=dict)
    short_connections: list[str] = field(default_factory=list)  # branches/switches with < 2 connected terminals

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
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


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
    for eq, ts in terminals.items():
        a = model.get(eq)
        u = bv.get(a.get("ConductingEquipment.BaseVoltage", "")) or vl.get(a.get("Equipment.EquipmentContainer", ""))
        if u:
            for _s, n in ts:
                if n:
                    node_voltage.setdefault(n, u)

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
    for eq, ts in terminals.items():
        cls = model.classes.get(eq)
        if cls not in SWITCH_CLASSES and cls not in BRANCH_CLASSES:
            continue
        nodes = [n for _s, n in ts if n]
        if len(nodes) < 2:
            short.append(eq)
        if cls in SWITCH_CLASSES and model.get(eq).get("Switch.normalOpen") == "true":
            open_switches[cls] += 1
            continue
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
                    dict(open_switches), short)

