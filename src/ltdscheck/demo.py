"""An invented network, so anyone can see a report without downloading operator data.

Everything here is made up: names, ratings and faults. Fault levels are worked out from the
network's own impedances, and a handful of realistic data problems are planted on purpose.
"""
from __future__ import annotations

import io
import math
import random
import zipfile
from xml.sax.saxutils import escape

_GB = "http://ofgem.gov.uk/ns/CIM/LTDS/Extensions#"
_NS = ('xmlns:cim="http://iec.ch/TC57/CIM100#" xmlns:md="http://iec.ch/TC57/61970-552/ModelDescription/1#" '
       f'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:gb="{_GB}"')
_NAMES = ("Ashcombe Barrowby Cawthorn Dunmere Elmstead Farleigh Gorsedale Hartwick Inglemoor Jesmoor Kettleby Larkfield "
          "Marlbrook Netherby Oakhanger Penwick Quarrendon Ravensby Silverdale Thornholt Upwell Venbridge Westerby Yarrowdale").split()
_SUFFIX = ("", " North", " Road", " Lane", " Park", " Mill")
_BASE_MVA = 100.0


class _Net:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.eq: list[str] = []
        self.sc: list[str] = []
        self.scr: list[str] = []
        self.cap: list[str] = []
        self.series: dict[tuple, str] = {}
        self.n = 0

    def obj(self, name: str, cls: str, into: list | None = None, oid: str = "", ns: str = "cim", **attrs) -> str:
        if not oid:
            self.n += 1
            oid = f"demo-{self.n:06d}"
        self._write(self.eq if into is None else into, ns, cls, f'rdf:ID="_{oid}"', attrs, name)
        return oid

    def about(self, cls: str, oid: str, into: list, **attrs) -> None:
        self._write(into, "cim", cls, f'rdf:about="#_{oid}"', attrs)

    @staticmethod
    def _write(into: list, ns: str, cls: str, ident: str, attrs: dict, name: str = "") -> None:
        rows = [f"<cim:IdentifiedObject.name>{escape(name)}</cim:IdentifiedObject.name>"] if name else []
        for k, v in attrs.items():
            k = k.replace("__", ".")
            if isinstance(v, str) and v.startswith("@"):
                rows.append(f'<{ns}:{k} rdf:resource="#_{v[1:]}"/>')
            elif isinstance(v, str) and v.startswith("http"):
                rows.append(f'<{ns}:{k} rdf:resource="{v}"/>')
            else:
                rows.append(f"<{ns}:{k}>{v}</{ns}:{k}>")
        into.append(f"<{ns}:{cls} {ident}>{''.join(rows)}</{ns}:{cls}>")

    def term(self, eq: str, node: str, seq: int = 1) -> str:
        return self.obj(f"T{seq}", "Terminal", ACDCTerminal__sequenceNumber=seq, Terminal__ConductingEquipment="@" + eq,
                        Terminal__ConnectivityNode="@" + node)

    def limit(self, term: str, kind: str, cls: str, seasons: tuple[float, float, float, float]) -> None:
        """A limit whose values are in a shared seasonal series, which is how NGED publishes them."""
        key = (cls, seasons)
        if key not in self.series:
            self.series[key] = self.obj("4season_" + "_".join(map(str, seasons)), f"{cls}Series", ns="gb",
                                        oid=f"demo-{cls}-{'-'.join(map(str, seasons))}")
            for i, (name, v) in enumerate(zip(("Spring", "Summer", "Autumn", "Winter"), seasons), 1):
                self.obj(name, f"{cls}DataPoint", ns="gb", oid=f"{self.series[key]}-{i}", **{f"{cls}DataPoint__intervalNumber": i, f"{cls}DataPoint__normalValue": v,
                                                              f"{cls}DataPoint__{cls}Series": "@" + self.series[key]})
        s = self.obj("Limits", "OperationalLimitSet", OperationalLimitSet__Terminal="@" + term)
        self.obj("Normal", cls, OperationalLimit__OperationalLimitSet="@" + s, OperationalLimit__OperationalLimitType="@" + kind,
                 **{f"{cls}__{cls}Series": "@" + self.series[key]})


def _build(future: bool) -> dict[str, bytes]:
    net = _Net(8)
    rng = net.rng
    kind, when = ("future", "2028-04-01") if future else ("existing", "2026-10-15")
    kv = {u: net.obj(f"{u} kV", "BaseVoltage", BaseVoltage__nominalVoltage=u) for u in (132, 33, 11)}
    normal = net.obj("Normal", "OperationalLimitType", OperationalLimitType__transformerReverseFlow="false")
    ratings = {132: ((40.0, 100.0), (31.5, 78.75)), 33: ((25.0, 62.5), (17.5, 43.75)), 11: ((20.0, 50.0), (13.1, 32.75))}
    names = [a + b for b in _SUFFIX for a in _NAMES]

    def bar(sub: str, u: int, name: str) -> tuple[str, str]:
        vl = net.obj(f"{u}kV {name}", "VoltageLevel", VoltageLevel__BaseVoltage="@" + kv[u], VoltageLevel__Substation="@" + sub)
        node = net.obj(f"{name} {u}kV bar", "ConnectivityNode", ConnectivityNode__ConnectivityNodeContainer="@" + vl)
        net.term(net.obj(f"{name} {u}kV BB1", "BusbarSection", Equipment__EquipmentContainer="@" + vl), node)
        return vl, node

    def fault(node: str, name: str, u: int, r: float, x: float, earth: float) -> None:
        """Publish the results for a node from its per-unit source impedance."""
        ohm = u * u / _BASE_MVA
        ik = 1.1 * u / (math.sqrt(3) * math.hypot(r, x) * ohm)
        kappa = 1.02 + 0.98 * math.exp(-3 * r / x)
        for kind, scale in (("threePhase", 1.0), ("singlePhase", earth)):
            net._write(net.scr, "gb", "ShortCircuitResultNode", f'rdf:ID="_{node}-{kind}"', {
                "ShortCircuitResult__faultKind": f"{_GB}ShortCircuitFaultKind.{kind}",
                "ShortCircuitResult__symmetricalBreakingCurrent": round(0.96 * ik * scale, 3),
                "ShortCircuitResult__peakCurrent": round(kappa * math.sqrt(2) * ik * scale, 3),
                "ShortCircuitResultNode__ConnectivityNode": "@" + node,
                "ShortCircuitResultNode__systemR": round(r * ohm, 5), "ShortCircuitResultNode__systemX": round(x * ohm, 5)}, "")

    def breaker(name: str, u: int, container: str, bus: str, z: tuple, bus_name: str, modern: float) -> str:
        """A breaker from the busbar to a new node, which is returned."""
        node = net.obj(f"{name} cct", "ConnectivityNode")
        b, m = ratings[u][0 if rng.random() < modern else 1]
        if rng.random() < 0.06:
            m = 32.75  # planted: making rating copied from older switchgear
        cb = net.obj(name, "Breaker", Equipment__EquipmentContainer="@" + container, Switch__normalOpen="false",
                     Switch__ratedCurrent=1.0 if rng.random() < 0.7 else rng.choice((630.0, 1250.0, 2000.0)))
        net.about("Breaker", cb, net.sc, Breaker__shortCircuitBreakingCapacity3Phase=b, Breaker__shortCircuitMakingCapacity3Phase=m,
                  Breaker__shortCircuitBreakingCapacity1Phase=b, Breaker__shortCircuitMakingCapacity1Phase=m)
        net.term(cb, bus, 1)
        net.term(cb, node, 2)
        fault(node, name, u, *z)
        return node

    def transformer(name: str, sub: str, hv: tuple, lv: tuple, mva: float, z: float, oid: str = "") -> None:
        t = net.obj(name, "PowerTransformer", oid=oid, Equipment__EquipmentContainer="@" + sub)
        t1, t2 = net.term(t, hv[1], 1), net.term(t, lv[1], 2)
        x = z / 100 * hv[0] ** 2 / mva
        for i, (term, u, xx) in enumerate(((t1, hv[0], x), (t2, lv[0], 0.0)), 1):
            net.obj(f"{name} W{i}", "PowerTransformerEnd", PowerTransformerEnd__PowerTransformer="@" + t, TransformerEnd__Terminal="@" + term,
                    TransformerEnd__endNumber=i, PowerTransformerEnd__ratedS=100.0, PowerTransformerEnd__ratedU=float(u),
                    PowerTransformerEnd__r=round(xx / 25, 5), PowerTransformerEnd__x=round(xx, 5))
        net.limit(t1, normal, "ApparentPowerLimit", (mva,) * 4)

    def line(name: str, u: int, n1: str, n2: str, km: float) -> tuple[float, float]:
        cable = u == 11 or rng.random() < 0.4
        r, x = (0.08, 0.11) if cable else (0.12, 0.38)
        ln = net.obj(name, "ACLineSegment", ConductingEquipment__BaseVoltage="@" + kv[u],
                     Conductor__length=round(km * (1000 if rng.random() < 0.01 else 1), 3),
                     ACLineSegment__r=round(r * km, 5), ACLineSegment__x=round(x * km, 5))
        net.about("ACLineSegment", ln, net.sc, ACLineSegment__r0=round(3 * r * km, 5), ACLineSegment__x0=round(3 * x * km, 5))
        t1 = net.term(ln, n1, 1)
        net.term(ln, n2, 2)
        if rng.random() < 0.93:
            amps = rng.choice((400.0, 530.0, 645.0))
            net.limit(t1, normal, "CurrentLimit", (round(0.95 * amps), round(0.88 * amps), round(0.95 * amps), amps))
        return r * km / (u * u / _BASE_MVA), x * km / (u * u / _BASE_MVA)

    def demand(gid: str, name: str, firm: float) -> None:
        load, growth = firm * rng.uniform(0.38, 0.99), rng.uniform(1.0, 1.09)
        if rng.random() < 0.05:
            load = firm * 1.04
        load *= growth if future else 1
        net.obj(name, "DemandGroup", oid=gid, ns="gb")
        net.obj(name, "FirmCapacity", net.cap, ns="gb", FirmCapacity__firmCapacityWinter=round(firm, 1),
                FirmCapacity__firmCapacitySummer=round(firm * 0.8, 1), FirmCapacity__DemandGroup="@" + gid)
        net.obj(name, "MaxNonCoincidentLoad", net.cap, ns="gb", MaxNonCoincidentLoad__maxLoadingWinter=round(load, 2),
                MaxNonCoincidentLoad__maxLoadingSummer=round(load * 0.68, 2), MaxNonCoincidentLoad__DemandGroup="@" + gid)

    for g in range(4):
        gname = names.pop(0)
        gsub = net.obj(f"{gname} GSP", "Substation")
        gvl, gbar = bar(gsub, 132, gname)
        src = (0.002, rng.uniform(0.017, 0.03))
        net.term(net.obj(f"{gname} infeed", "EquivalentInjection", Equipment__EquipmentContainer="@" + gvl), gbar)
        fault(gbar, gname, 132, *src, 1.05)
        for _b in range(4):
            bname = names.pop(0)
            bsub = net.obj(f"{bname} 132/33kV", "Substation")
            _hvl, hbar = bar(bsub, 132, bname)
            out = breaker(f"{gname} to {bname} CB", 132, gvl, gbar, (*src, 1.05), gname, 0.7)
            lr, lx = line(f"{gname} - {bname}", 132, out, hbar, rng.uniform(4, 28))
            zh = (src[0] + lr, src[1] + lx)
            fault(hbar, bname, 132, *zh, 0.95)
            bvl, bbar = bar(bsub, 33, bname)
            mva, z = rng.choice((60.0, 90.0)), rng.uniform(17, 26)
            for i in (1, 2):
                transformer(f"{bname} GT{i}", bsub, (132, hbar), (33, bbar), mva, z)
            zb = (zh[0] + z / 100 / 25 * _BASE_MVA / mva / 2, zh[1] + z / 100 * _BASE_MVA / mva / 2)
            fault(bbar, bname, 33, *zb, 0.35)
            demand(f"demo-dg-{bname.replace(' ', '')}", f"{bname} 132/33", mva)
            for _p in range(4):
                pname = names.pop(0) if names else f"Demo {net.n}"
                psub = net.obj(f"{pname} 33/11kV", "Substation")
                _pv, pbar = bar(psub, 33, pname)
                circuit = net.obj(f"{bname} - {pname}", "Line")
                # Like the real data, some breakers sit in a Line container, not a substation
                out = breaker(f"{bname} to {pname} CB", 33, circuit if rng.random() < 0.3 else bvl, bbar, (*zb, 0.35), bname, 0.75)
                lr, lx = line(f"{bname} - {pname}", 33, out, pbar, rng.uniform(1, 11))
                zp = (zb[0] + lr, zb[1] + lx)
                fault(pbar, pname, 33, *zp, 0.3)
                lvl, lbar = bar(psub, 11, pname)
                mva, z = rng.choice((15.0, 24.0, 38.0)), rng.uniform(12, 22)
                replaced = _b == 1 and _p == 2 and mva < 38  # these get bigger units, under new ids, in the future model
                if replaced and future:
                    mva = 38.0
                for i in (1, 2):
                    transformer(f"{pname} T{i}", psub, (33, pbar), (11, lbar), mva, z, f"demo-tx-{kind}-{net.n}" if replaced else "")
                units = 2 if mva < 30 or future else 1.55  # the future model runs the larger units fully in parallel, so fault levels rise
                zl = (zp[0] + z / 2500 * _BASE_MVA / mva / units, zp[1] + z / 100 * _BASE_MVA / mva / units)
                fault(lbar, pname, 11, *zl, 1.04)
                demand(f"demo-dg-{pname.replace(' ', '')}", f"{pname} 33/11", mva)
                for f in range(1, rng.randint(6, 11)):
                    out = breaker(f"{pname} feeder {f}", 11, lvl, lbar, (*zl, 1.04), pname, 0.85)
                    end = net.obj(f"{pname} fdr {f} end", "ConnectivityNode")
                    line(f"{pname} feeder {f}", 11, out, end, rng.uniform(0.4, 5))

    def doc(profile: str, body: list[str]) -> bytes:
        head = (f'<md:FullModel rdf:about="urn:uuid:demo-{kind}-{profile}"><md:Model.scenarioTime>{when}T00:00:00Z</md:Model.scenarioTime>'
                f'<md:Model.created>2026-11-30T00:00:00Z</md:Model.created>'
                f'<md:Model.profile>http://ofgem.gov.uk/ns/CIM/LTDS/{profile[0].upper() + profile[1:]}/1.0</md:Model.profile>'
                f'<gb:FullModel.kind rdf:resource="{_GB}FullModelKind.{kind}"/>'
                f'<gb:Model.licenceArea rdf:resource="{_GB}LicenceAreaKind.DEMO"/>'
                f'<gb:Model.profileKind rdf:resource="{_GB}ProfileKind.{profile}"/></md:FullModel>')
        return f'<?xml version="1.0" encoding="UTF-8"?>\n<rdf:RDF {_NS}>{head}{"".join(body)}</rdf:RDF>'.encode()

    return {f"{kind}_EQ.xml": doc("equipment", net.eq), f"{kind}_SC.xml": doc("shortCircuit", net.sc),
            f"{kind}_SCR.xml": doc("shortCircuitResult", net.scr), f"{kind}_SYSCAP.xml": doc("systemCapacity", net.cap)}


def demo_zip() -> bytes:
    """The demo network as a zip, laid out like an operator's download."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in {**_build(False), **_build(True)}.items():
            zf.writestr(name, data)
    return buf.getvalue()
