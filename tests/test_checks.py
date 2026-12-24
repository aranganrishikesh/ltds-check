import io
import json
import zipfile

import pytest

import ltdscheck as lc
from ltdscheck import model as model_mod
from ltdscheck.cli import main


def codes(findings):
    return {f.code: f for f in findings}


def existing(path):
    return next(m for m in lc.load(str(path)) if m.kind == "existing")


def test_loads_folder_and_groups_models(mini_dir):
    models = lc.load(str(mini_dir))
    assert [m.kind for m in models] == ["existing", "future"]
    m = models[0]
    assert m.licence_area == "TEST"
    assert m.profiles == ["equipment", "shortCircuit", "shortCircuitResult", "systemCapacity"]
    # SC profile attributes are merged onto the EQ breaker
    assert m.get("br1")["Breaker.shortCircuitBreakingCapacity3Phase"] == "13.1"


def test_nested_zip_gives_same_model(mini_dir, mini_nested_zip):
    a, b = existing(mini_dir), existing(mini_nested_zip)
    assert a.classes == b.classes and a.attrs == b.attrs


def test_topology_finds_unsupplied_section(mini_dir):
    m = existing(mini_dir)
    topo = lc.build(m)
    assert len(topo.sections) == 2          # br2 is normally open
    f = codes(lc.run_all(m, topo)[1])["TOPO-001"]
    assert f.severity == "error" and f.count == 1
    assert {e["name"] for e in f.examples} == {"N3", "N4"}


def test_data_quality_findings(mini_dir):
    f = codes(lc.run_all(existing(mini_dir))[1])
    assert f["LINE-003"].examples[0]["x_ohm_per_km"] == 5.0
    assert f["SW-001"].count == 1            # 1 A placeholder on br1
    assert f["SW-002"].count == 1            # br2: 31.5 kA break / 32.75 kA make
    assert f["FL-002"].count == 1            # BB2 has no published fault level
    assert "FL-001" not in f                 # published result matches its source impedance


def test_switchgear_duty(mini_dir):
    _s, findings, duty, _h = lc.run_all(existing(mini_dir))
    worst = {(d.breaker, d.quantity): d for d in duty}
    b = worst[("Breaker 1", "breaking")]
    assert b.utilisation == pytest.approx(14.0 / 13.1)
    assert b.substation == "Alpha 33/11kV" and b.kv == 11.0
    assert worst[("Breaker 1", "making")].utilisation == pytest.approx(36.0 / 32.75)
    assert codes(findings)["DUTY-B"].count == 1


def test_demand_headroom(mini_dir):
    _s, findings, _d, headroom = lc.run_all(existing(mini_dir))
    winter = next(h for h in headroom if h.season == "winter")
    assert winter.headroom_mva == pytest.approx(-1.0)
    assert codes(findings)["CAP-001"].count == 1


def test_cli_writes_reports(mini_dir, tmp_path, capsys):
    out = tmp_path / "report"
    assert main([str(mini_dir), "-o", str(out)]) == 0
    data = json.loads((out / "ltds-check.json").read_text(encoding="utf-8"))
    assert data["models"][0]["summary"]["breakers"] == 2
    page = (out / "ltds-check.html").read_text(encoding="utf-8")
    assert "Alpha 33/11kV" in page and "Demand headroom" in page
    names = {p.name for p in out.iterdir()}
    assert any(n.endswith("switchgear-duty.csv") for n in names) and any(n.endswith("demand-headroom.csv") for n in names)
    assert main([str(mini_dir), "-o", str(out), "--fail-on", "error"]) == 1
    assert "TOPO-001" in capsys.readouterr().out


def test_refuses_deeply_nested_zips(tmp_path, monkeypatch):
    monkeypatch.setattr(model_mod, "MAX_NESTING", 1)
    data = b""
    for _ in range(3):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("inner.zip" if data else "x.xml", data or b"<x/>")
        data = buf.getvalue()
    p = tmp_path / "deep.zip"
    p.write_bytes(data)
    with pytest.raises(ValueError, match="nested"):
        lc.load(str(p))


def test_refuses_xml_entities(tmp_path):
    evil = (b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:cim="http://iec.ch/TC57/CIM100#">'
            b'<cim:Substation rdf:ID="_s"><cim:IdentifiedObject.name>&x;</cim:IdentifiedObject.name></cim:Substation></rdf:RDF>')
    (tmp_path / "e.xml").write_bytes(evil)
    with pytest.raises(lc.LoadError, match="entities"):
        lc.load(str(tmp_path))


def test_report_escapes_names(mini_dir, tmp_path):
    # Names come from downloaded files: they must never become markup in the report.
    p = mini_dir / "EQ.xml"
    p.write_bytes(p.read_bytes().replace(b"Alpha 33/11kV", b"&lt;img src=x onerror=alert(1)&gt;"))
    out = tmp_path / "r"
    main([str(mini_dir), "-o", str(out), "--format", "html"])
    assert "<img src=x" not in (out / "ltds-check.html").read_text(encoding="utf-8")
