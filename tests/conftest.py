"""A tiny synthetic LTDS CIM model with one known problem of each kind."""
import io
import zipfile

import pytest

NS = ('xmlns:cim="http://iec.ch/TC57/CIM100#" xmlns:eu="http://iec.ch/TC57/CIM100-European#" '
      'xmlns:md="http://iec.ch/TC57/61970-552/ModelDescription/1#" '
      'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:gb="http://ofgem.gov.uk/ns/CIM/LTDS/Extensions#"')
GB = "http://ofgem.gov.uk/ns/CIM/LTDS/Extensions#"


def header(mid, profile, kind="existing", when="2026-10-15"):
    return (f'<md:FullModel rdf:about="urn:uuid:{mid}"><md:Model.scenarioTime>{when}T00:00:00Z</md:Model.scenarioTime>'
            f'<md:Model.created>2026-11-16T00:00:00Z</md:Model.created>'
            f'<gb:FullModel.kind rdf:resource="{GB}FullModelKind.{kind}"/>'
            f'<gb:Model.licenceArea rdf:resource="{GB}LicenceAreaKind.TEST"/>'
            f'<gb:Model.profileKind rdf:resource="{GB}ProfileKind.{profile}"/></md:FullModel>')


def doc(mid, profile, body, kind="existing", when="2026-10-15"):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<rdf:RDF {NS}>{header(mid, profile, kind, when)}{body}</rdf:RDF>'.encode()


def obj(cls, oid, name, **attrs):
    inner = f"<cim:IdentifiedObject.name>{name}</cim:IdentifiedObject.name>"
    for k, v in attrs.items():
        tag = k.replace("__", ".")
        prefix = "gb" if tag.startswith(("gb.",)) else "cim"
        tag = tag[3:] if tag.startswith("gb.") else tag
        if isinstance(v, str) and v.startswith("#"):
            inner += f'<{prefix}:{tag} rdf:resource="#_{v[1:]}"/>'
        else:
            inner += f"<{prefix}:{tag}>{v}</{prefix}:{tag}>"
    p = "gb" if cls in ("DemandGroup", "FirmCapacity", "MaxNonCoincidentLoad", "ShortCircuitResultNode") else "cim"
    return f'<{p}:{cls} rdf:ID="_{oid}">{inner}</{p}:{cls}>'


def about(cls, oid, **attrs):
    inner = "".join(f"<gb:{k.replace('__', '.')}>{v}</gb:{k.replace('__', '.')}>" for k, v in attrs.items())
    return f'<cim:{cls} rdf:about="#_{oid}">{inner}</cim:{cls}>'


def term(oid, eq, node, seq=1):
    return obj("Terminal", oid, oid, ACDCTerminal__sequenceNumber=seq, Terminal__ConductingEquipment=f"#{eq}",
               Terminal__ConnectivityNode=f"#{node}")


def files():
    eq = "".join([
        obj("BaseVoltage", "bv11", "11 kV", BaseVoltage__nominalVoltage=11.0),
        obj("Substation", "s1", "Alpha 33/11kV"),
        obj("VoltageLevel", "vl1", "11kV Alpha", VoltageLevel__BaseVoltage="#bv11", VoltageLevel__Substation="#s1"),
        *[obj("ConnectivityNode", f"n{i}", f"N{i}") for i in range(1, 5)],
        obj("EquivalentInjection", "ei", "Grid infeed", Equipment__EquipmentContainer="#vl1"), term("t_ei", "ei", "n1"),
        obj("BusbarSection", "bb1", "BB1", Equipment__EquipmentContainer="#vl1"), term("t_bb1", "bb1", "n1"),
        obj("BusbarSection", "bb2", "BB2", Equipment__EquipmentContainer="#vl1"), term("t_bb2", "bb2", "n2"),
        # closed breaker with placeholder continuous rating
        obj("Breaker", "br1", "Breaker 1", Equipment__EquipmentContainer="#vl1", Switch__normalOpen="false", Switch__ratedCurrent=1.0),
        term("t_br1a", "br1", "n1", 1), term("t_br1b", "br1", "n2", 2),
        # normally open breaker: n3/n4 have no infeed
        obj("Breaker", "br2", "Breaker 2", Equipment__EquipmentContainer="#vl1", Switch__normalOpen="true", Switch__ratedCurrent=630.0),
        term("t_br2a", "br2", "n2", 1), term("t_br2b", "br2", "n3", 2),
        # line with 5 ohm/km reactance (implausible)
        obj("ACLineSegment", "l1", "Line 1", ConductingEquipment__BaseVoltage="#bv11", Conductor__length=1.0,
            ACLineSegment__r=0.5, ACLineSegment__x=5.0),
        term("t_l1a", "l1", "n3", 1), term("t_l1b", "l1", "n4", 2),
        obj("DemandGroup", "dg1", "Alpha 33 11"),
        # 33/11 kV transformer: ratedS holds a 100 MVA study base; the real 10 MVA rating is in the limits.
        obj("BaseVoltage", "bv33", "33 kV", BaseVoltage__nominalVoltage=33.0),
        obj("VoltageLevel", "vl33", "33kV Alpha", VoltageLevel__BaseVoltage="#bv33", VoltageLevel__Substation="#s1"),
        obj("ConnectivityNode", "n5", "N5", ConnectivityNode__ConnectivityNodeContainer="#vl33"),
        obj("PowerTransformer", "t1", "33/11kV T1", Equipment__EquipmentContainer="#s1"),
        term("t_t1a", "t1", "n5", 1), term("t_t1b", "t1", "n1", 2),
        obj("PowerTransformerEnd", "e1", "T1 HV", PowerTransformerEnd__PowerTransformer="#t1", TransformerEnd__Terminal="#t_t1a",
            TransformerEnd__endNumber=1, PowerTransformerEnd__ratedS=100.0, PowerTransformerEnd__ratedU=33.0,
            PowerTransformerEnd__r=0.5, PowerTransformerEnd__x=10.89),
        obj("PowerTransformerEnd", "e2", "T1 LV", PowerTransformerEnd__PowerTransformer="#t1", TransformerEnd__Terminal="#t_t1b",
            TransformerEnd__endNumber=2, PowerTransformerEnd__ratedS=100.0, PowerTransformerEnd__ratedU=11.0,
            PowerTransformerEnd__r=0.0, PowerTransformerEnd__x=0.0),
        obj("OperationalLimitType", "olt", "Transformer_apparentPower_normal_direction", OperationalLimitType__transformerReverseFlow="false"),
        obj("OperationalLimitSet", "ols", "T1 HV limits", OperationalLimitSet__Terminal="#t_t1a"),
        obj("ApparentPowerLimit", "apl", "T1 winding_1", OperationalLimit__OperationalLimitSet="#ols",
            OperationalLimit__OperationalLimitType="#olt", ApparentPowerLimit__normalValue=10.0),
    ])
    sc = "".join([
        about("Breaker", "br1", Breaker__shortCircuitBreakingCapacity3Phase=13.1, Breaker__shortCircuitMakingCapacity3Phase=32.75,
              Breaker__shortCircuitBreakingCapacity1Phase=13.1, Breaker__shortCircuitMakingCapacity1Phase=32.75),
        about("Breaker", "br2", Breaker__shortCircuitBreakingCapacity3Phase=31.5, Breaker__shortCircuitMakingCapacity3Phase=32.75),
    ])
    # source impedance chosen so IEC 60909 initial current is ~15 kA at 11 kV
    r, x = 0.05, 0.46
    scr = "".join([
        f'<gb:ShortCircuitResultNode rdf:ID="_r1"><cim:IdentifiedObject.name>N1.3ph</cim:IdentifiedObject.name>'
        f'<gb:ShortCircuitResult.faultKind rdf:resource="{GB}ShortCircuitFaultKind.threePhase"/>'
        f'<gb:ShortCircuitResult.symmetricalBreakingCurrent>14.0</gb:ShortCircuitResult.symmetricalBreakingCurrent>'
        f'<gb:ShortCircuitResult.peakCurrent>36.0</gb:ShortCircuitResult.peakCurrent>'
        f'<gb:ShortCircuitResultNode.ConnectivityNode rdf:resource="#_n1"/>'
        f'<gb:ShortCircuitResultNode.systemR>{r}</gb:ShortCircuitResultNode.systemR>'
        f'<gb:ShortCircuitResultNode.systemX>{x}</gb:ShortCircuitResultNode.systemX></gb:ShortCircuitResultNode>'
    ])
    syscap = "".join([
        obj("FirmCapacity", "fc1", "Alpha", gb__FirmCapacity__firmCapacityWinter=10.0, gb__FirmCapacity__firmCapacitySummer=8.0,
            gb__FirmCapacity__DemandGroup="#dg1"),
        obj("MaxNonCoincidentLoad", "ml1", "Alpha", gb__MaxNonCoincidentLoad__maxLoadingWinter=11.0,
            gb__MaxNonCoincidentLoad__maxLoadingSummer=6.0, gb__MaxNonCoincidentLoad__DemandGroup="#dg1"),
    ])
    future_eq = obj("DemandGroup", "dg1", "Alpha 33 11")
    future_sys = obj("MaxNonCoincidentLoad", "ml1", "Alpha", gb__MaxNonCoincidentLoad__maxLoadingWinter=11.5,
                     gb__MaxNonCoincidentLoad__maxLoadingSummer=9.0, gb__MaxNonCoincidentLoad__DemandGroup="#dg1")
    return {"FUTURE_EQ.xml": doc("feq", "equipment", future_eq, "future", "2027-04-01"),
            "FUTURE_SYSCAP.xml": doc("fsys", "systemCapacity", future_sys, "future", "2027-04-01"),
            "EQ.xml": doc("eq", "equipment", eq), "SC.xml": doc("sc", "shortCircuit", sc),
            "SCR.xml": doc("scr", "shortCircuitResult", scr), "SYSCAP.xml": doc("sys", "systemCapacity", syscap)}


@pytest.fixture
def mini_dir(tmp_path):
    for name, data in files().items():
        (tmp_path / name).write_bytes(data)
    return tmp_path


@pytest.fixture
def mini_nested_zip(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        for name, data in files().items():
            z.writestr(name, data)
    outer = tmp_path / "area.zip"
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("AREA/LTDS_TEST_FaultLevel_Existing.zip", inner.getvalue())
    return outer
