"""Transformers, fault levels, forecasts, comparison, demo network, exports and error handling."""
import csv
import importlib.util
import io
import pathlib
import urllib.error

import pytest
from conftest import about, doc, files, obj, term

import ltdscheck as lc
from ltdscheck.browser import check as browser_check
from ltdscheck.cli import main
from ltdscheck.demo import demo_zip
from ltdscheck.report import to_markdown, write


def write_model(folder, **profiles):
    for name, body in profiles.items():
        (folder / f"{name}.xml").write_bytes(body)
    return folder


def by_code(result):
    return {f.code: f for f in result.findings}


@pytest.fixture
def mini(mini_dir):
    return lc.run_models(lc.load(str(mini_dir)))[0]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    p = tmp_path_factory.mktemp("demo") / "demo.zip"
    p.write_bytes(demo_zip())
    return lc.run_models(lc.load(str(p)))


# ---- transformers

def test_transformer_uses_operational_limit_not_rated_s(mini):
    t = mini.transformers[0]
    assert (t.hv_kv, t.lv_kv, t.rated_s_mva, t.limit_mva) == (33.0, 11.0, 100.0, 10.0)
    # 10.89 ohm at 33 kV on 10 MVA: 100 * |0.5 + j10.89| * 10 / 33^2
    assert t.z_percent == pytest.approx(10.01, abs=0.01)
    assert by_code(mini)["TX-003"].count == 1


def _with_limit(folder, value, reverse="false", cls="ApparentPowerLimit"):
    f = files()
    extra = (obj("OperationalLimitType", "olt2", "Other", OperationalLimitType__transformerReverseFlow=reverse)
             + obj("OperationalLimitSet", "ols2", "More", OperationalLimitSet__Terminal="#t_t1a")
             + obj(cls, "apl2", "More", OperationalLimit__OperationalLimitSet="#ols2", OperationalLimit__OperationalLimitType="#olt2",
                   **{f"{cls}__normalValue": value}))
    f["EQ.xml"] = f["EQ.xml"].replace(b"</rdf:RDF>", extra.encode() + b"</rdf:RDF>")
    write_model(folder, **{k[:-4]: v for k, v in f.items()})
    return lc.run_models(lc.load(str(folder)))[0].transformers[0]


def test_lowest_forward_limit_wins_and_reverse_is_ignored(tmp_path):
    a, b, c = (tmp_path / x for x in "abc")
    for d in (a, b, c):
        d.mkdir()
    t = _with_limit(a, 8.0)
    assert (t.limit_mva, t.limit_max_mva) == (8.0, 10.0)
    assert _with_limit(b, 5.0, reverse="true").limit_mva == 10.0
    assert _with_limit(c, 100.0, cls="CurrentLimit").limit_mva == pytest.approx(5.716, abs=0.001)  # sqrt3 * 33 kV * 100 A


def test_seasonal_limit_series(tmp_path):
    """NGED's layout: the limit has no value of its own, only a link to a shared series of seasonal values."""
    f = files()
    f["EQ.xml"] = f["EQ.xml"].replace(
        b"<cim:ApparentPowerLimit.normalValue>10.0</cim:ApparentPowerLimit.normalValue>",
        b'<gb:ApparentPowerLimit.ApparentPowerLimitSeries rdf:resource="#_ser"/>')
    points = "".join(obj(f"{cls}DataPoint", f"{cls}{i}", str(i), **{f"gb__{cls}DataPoint__normalValue": v, f"gb__{cls}DataPoint__{cls}Series": f"#{ser}"})
                     for cls, ser, values in (("ApparentPowerLimit", "ser", (12.0, 9.0, 12.0, 15.0)), ("CurrentLimit", "amps", (380, 350, 380, 400)))
                     for i, v in enumerate(values, 1))
    line = (obj("OperationalLimitSet", "ls", "Line", OperationalLimitSet__Terminal="#t_l1a")
            + obj("CurrentLimit", "cl", "Line", OperationalLimit__OperationalLimitSet="#ls", gb__CurrentLimit__CurrentLimitSeries="#amps"))
    f["EQ.xml"] = f["EQ.xml"].replace(b"</rdf:RDF>", (points + line).encode() + b"</rdf:RDF>")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    t = r.transformers[0]
    assert (t.limit_mva, t.limit_max_mva) == (9.0, 15.0)
    assert t.z_percent == pytest.approx(9.01, abs=0.01)
    assert "LINE-005" not in by_code(r)
    ln = r.lines[0]
    # The points here are named 1 to 4, not by season, so only the lowest is known
    assert (ln.lowest_a, ln.summer_a, ln.kv, ln.length_km) == (350, None, 11.0, 1.0)
    assert ln.lowest_mva == pytest.approx(6.668, abs=0.001)


def test_line_table(demo):
    rated = [x for x in demo[0].lines if x.lowest_a]
    assert len(demo[0].lines) == demo[0].summary["line_sections"] and rated
    assert all(x.lowest_a == x.summer_a < x.spring_a == x.autumn_a < x.winter_a for x in rated)
    assert any(x.from_end.endswith("kV") and x.to_end.endswith("kV") and x.from_end != x.to_end for x in rated)


def test_no_percent_impedance_on_the_study_base(tmp_path):
    f = files()
    text = f["EQ.xml"].replace(b"ApparentPowerLimit.normalValue", b"ApparentPowerLimit.other")
    more = "".join(obj("PowerTransformerEnd", f"x{i}", f"X{i}", PowerTransformerEnd__ratedS=100.0, PowerTransformerEnd__ratedU=11.0,
                       PowerTransformerEnd__x=1.0) for i in range(12))
    f["EQ.xml"] = text.replace(b"</rdf:RDF>", more.encode() + b"</rdf:RDF>")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    assert r.transformers[0].z_percent is None
    assert "no operational limits" in by_code(r)["TX-001"].detail


def test_profiles_left_out_are_not_called_unusable(mini_dir):
    existing, future = lc.run_models(lc.load(str(mini_dir)))
    assert {"Breaker breaking rating", "Busbar fault level", "Demand group headroom"} <= {u.what for u in existing.usability}
    assert future.usability == []


def test_winding_connected_at_wrong_voltage(tmp_path):
    f = files()
    f["EQ.xml"] = f["EQ.xml"].replace(b"ratedU>33.0<", b"ratedU>132.0<")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    assert by_code(r)["TX-005"].examples == [{"name": "T1 HV", "ratedU_kV": 132.0, "node_kV": 33.0}]


# ---- topology and references

def test_breaker_in_a_line_container_gets_its_substation(tmp_path):
    f = files()
    extra = obj("Line", "ln", "Alpha - Beta") + obj("ConnectivityNode", "n9", "N9")
    text = f["EQ.xml"].decode().replace("</rdf:RDF>", extra + "</rdf:RDF>")
    head, tail = text.split('<cim:Breaker rdf:ID="_br1">', 1)
    text = head + '<cim:Breaker rdf:ID="_br1">' + tail.replace('rdf:resource="#_vl1"', 'rdf:resource="#_ln"', 1)
    f["EQ.xml"] = text.encode()
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    assert {d.substation for d in r.duty if d.breaker == "Breaker 1"} == {"Alpha 33/11kV"}


def test_missing_reference_and_voltage_conflict(tmp_path):
    body = "".join([
        obj("BaseVoltage", "b11", "11", BaseVoltage__nominalVoltage=11), obj("BaseVoltage", "b33", "33", BaseVoltage__nominalVoltage=33),
        obj("ConnectivityNode", "a", "A"), obj("ConnectivityNode", "b", "B"),
        obj("ACLineSegment", "x", "Line X", ConductingEquipment__BaseVoltage="#b11", ACLineSegment__r=0.1, ACLineSegment__x=0.1),
        obj("ACLineSegment", "y", "Line Y", ConductingEquipment__BaseVoltage="#b33", ACLineSegment__r=0.1, ACLineSegment__x=0.1),
        term("x1", "x", "a", 1), term("x2", "x", "b", 2), term("y1", "y", "b", 1), term("y2", "y", "gone", 2)])
    write_model(tmp_path, EQ=doc("m", "equipment", body))
    f = by_code(lc.run_models(lc.load(str(tmp_path)))[0])
    assert f["REF-001"].count == 1 and "ConnectivityNode" in f["REF-001"].detail
    assert [e["name"] for e in f["TOPO-003"].examples] == ["B"]
    assert f["LINE-005"].count == 2


def test_equivalent_branches_may_join_voltages(tmp_path):
    """NGED South Wales links its supply points with equivalent branches between 33, 66 and 132 kV."""
    f = files()
    extra = (obj("EquivalentBranch", "eq", "33/11kV equivalent", ConductingEquipment__BaseVoltage="#bv33")
             + term("eq1", "eq", "n5", 1) + term("eq2", "eq", "n1", 2))
    f["EQ.xml"] = f["EQ.xml"].replace(b"</rdf:RDF>", extra.encode() + b"</rdf:RDF>")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    assert "TOPO-003" not in by_code(r) and r.faults[0].kv == 11.0


def test_section_fed_across_a_boundary_is_not_an_error(tmp_path):
    f = files()
    point = '<eu:BoundaryPoint rdf:ID="_bp"><eu:BoundaryPoint.ConnectivityNode rdf:resource="#_n4"/></eu:BoundaryPoint>'
    f["EQ.xml"] = f["EQ.xml"].replace(b"</rdf:RDF>", point.encode() + b"</rdf:RDF>")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    codes = by_code(lc.run_models(lc.load(str(tmp_path)))[0])
    assert "TOPO-001" not in codes and "1 supplied only across a boundary" in codes["TOPO-000"].detail


def test_low_impedance_is_expected_of_a_regulator(tmp_path):
    for d, lv in ((tmp_path / "tx", b"11.0"), (tmp_path / "regulator", b"33.0")):
        d.mkdir()
        f = files()
        f["EQ.xml"] = f["EQ.xml"].replace(b"PowerTransformerEnd.x>10.89<", b"PowerTransformerEnd.x>0.6<").replace(
            b"ratedU>11.0<", b"ratedU>" + lv + b"<").replace(b"nominalVoltage>11.0<", b"nominalVoltage>" + lv + b"<")
        write_model(d, **{k[:-4]: v for k, v in f.items()})
    assert "TX-004" in by_code(lc.run_models(lc.load(str(tmp_path / "tx")))[0])
    assert "TX-004" not in by_code(lc.run_models(lc.load(str(tmp_path / "regulator")))[0])


def test_default_making_rating_is_pointed_out(demo):
    assert "same making rating, 32.75 kA" in by_code(demo[0])["SW-002"].detail


# ---- fault levels

def test_fault_level_table(mini):
    f = mini.faults[0]
    assert f.busbar and f.kv == 11.0 and f.substation == "Alpha 33/11kV"
    assert f.three_phase_mva == pytest.approx(266.7, abs=0.1)   # sqrt3 * 11 * 14
    assert f.x_over_r == pytest.approx(9.2)
    assert "FL-003" not in by_code(mini)


def test_implausibly_high_fault_level(tmp_path):
    f = files()
    f["SCR.xml"] = f["SCR.xml"].replace(b">14.0<", b">49.9<")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    assert by_code(lc.run_models(lc.load(str(tmp_path)))[0])["FL-003"].examples[0]["fault_kA"] == 49.9


def test_ofgem_profile_names_are_understood(tmp_path):
    """The 2024 Ofgem profile names some classes differently from NGED's files."""
    f = files()
    f["SC.xml"] = doc("sc", "shortCircuit", about("Breaker", "br1", ProtectedSwitch__breakingCapacity=13.1, ProtectedSwitch__makingCapacity=32.75))
    f["SCR.xml"] = f["SCR.xml"].replace(b"gb:ShortCircuitResultNode rdf", b"gb:StateShortCircuitResult rdf").replace(
        b"</gb:ShortCircuitResultNode>", b"</gb:StateShortCircuitResult>").replace(
        b'<gb:ShortCircuitResultNode.ConnectivityNode rdf:resource="#_n1"/>', b'<gb:StateShortCircuitResult.Terminal rdf:resource="#_t_bb1"/>')
    for name in ("EQ.xml", "SYSCAP.xml"):
        f[name] = f[name].replace(b"MaxNonCoincidentLoad", b"MaximumLoading").replace(b"DemandGroup", b"BusbarGroup")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items() if "FUTURE" not in k})
    r = lc.run_models(lc.load(str(tmp_path)))[0]
    assert r.duty[0].utilisation == pytest.approx(36.0 / 32.75)
    assert min(h.headroom_mva for h in r.headroom) == pytest.approx(-1.0)


# ---- forecast and comparison

def test_forecast_headroom(mini):
    summer = next(h for h in mini.headroom if h.season == "summer")
    assert summer.headroom_mva == pytest.approx(2.0)
    assert summer.forecast_headroom_mva == pytest.approx(-1.0)  # firm 8 from today, load 9 from the future model
    assert summer.forecast_date == "2027-04-01"
    f = by_code(mini)["CAP-002"]
    assert f.count == 1 and f.examples[0]["season"] == "summer"


def test_one_value_for_the_whole_year(tmp_path):
    f = {k: v for k, v in files().items() if "FUTURE" not in k}
    for name in ("maxLoading", "firmCapacity"):
        f["SYSCAP.xml"] = f["SYSCAP.xml"].replace(f"{name}Winter".encode(), name.encode()).replace(f".{name}Summer".encode(), b".unused")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    rows = lc.run_models(lc.load(str(tmp_path)))[0].headroom
    assert [(h.season, h.headroom_mva) for h in rows] == [("annual", -1.0)]


def test_partial_future_model_is_not_compared(mini_dir):
    future = lc.run_models(lc.load(str(mini_dir)))[1]
    assert future.changes is None   # it has demand data only: comparing would report everything as removed


def test_comparison_of_full_models(tmp_path):
    now = {k[:-4]: v for k, v in files().items() if "FUTURE" not in k}
    write_model(tmp_path, **now)
    later = {f"F_{k}": v.replace(b"FullModelKind.existing", b"FullModelKind.future").replace(b"2026-10-15", b"2028-04-01") for k, v in now.items()}
    later["F_EQ"] = later["F_EQ"].replace(b"</rdf:RDF>", obj("Substation", "s2", "Beta 33/11kV").encode() + b"</rdf:RDF>")
    later["F_SCR"] = later["F_SCR"].replace(b">14.0<", b">16.1<")
    write_model(tmp_path, **later)
    c = lc.run_models(lc.load(str(tmp_path)))[1].changes
    assert c.added == {"Substation": ["Beta 33/11kV"]} and c.removed == {}
    assert c.fault_levels == [{"node": "N1", "kV": 11.0, "now_kA": 14.0, "future_kA": 16.1, "change": 0.15}]


def _two_models(folder, edit):
    """The small model today, and the same network in 2028 after `edit` has changed the text of each file."""
    now = {k[:-4]: v for k, v in files().items() if "FUTURE" not in k}
    later = {f"F_{k}": edit(v).replace(b"FullModelKind.existing", b"FullModelKind.future").replace(b"2026-10-15", b"2028-04-01") for k, v in now.items()}
    write_model(folder, **now, **later)
    return lc.run_models(lc.load(str(folder)))[1].changes


def test_replaced_transformer_is_re_rated_not_added_and_removed(tmp_path):
    def edit(data):
        return data.replace(b'"_t1"', b'"_t1new"').replace(b'"#_t1"', b'"#_t1new"').replace(b"normalValue>10.0<", b"normalValue>30.0<")
    c = _two_models(tmp_path, edit)
    assert c.added == {} and c.removed == {} and c.renewed == {"PowerTransformer": 1}
    assert c.ratings == [{"name": "33/11kV T1", "class": "PowerTransformer", "unit": "MVA", "now": 10.0, "future": 30.0,
                          "change": 2.0, "new_id": True}]


def test_breaker_re_rated_under_the_same_id(tmp_path):
    c = _two_models(tmp_path, lambda d: d.replace(b"3Phase>13.1<", b"3Phase>25.0<"))
    assert [(x["name"], x["unit"], x["now"], x["future"], x["new_id"]) for x in c.ratings] == [("Breaker 1", "kA", 13.1, 25.0, False)]
    assert c.renewed == {}


def test_items_sharing_a_name_are_not_paired(tmp_path):
    extra = obj("Substation", "x1", "Twin") + obj("Substation", "x2", "Twin")
    now = {k[:-4]: v for k, v in files().items() if "FUTURE" not in k}
    now["EQ"] = now["EQ"].replace(b"</rdf:RDF>", extra.encode() + b"</rdf:RDF>")
    later = {f"F_{k}": v.replace(b"FullModelKind.existing", b"FullModelKind.future").replace(b"2026-10-15", b"2028-04-01").replace(b'"_x', b'"_y')
             for k, v in now.items()}
    write_model(tmp_path, **now, **later)
    c = lc.run_models(lc.load(str(tmp_path)))[1].changes
    assert c.added == c.removed == {"Substation": ["Twin", "Twin"]}


# ---- several areas

def test_areas_side_by_side(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        write_model(d, **{k[:-4]: v if d is a else v.replace(b"LicenceAreaKind.TEST", b"LicenceAreaKind.OTHER") for k, v in files().items() if "FUTURE" not in k})
    results = lc.run_models(lc.load(str(a), str(b)))
    names, rows = lc.side_by_side(results)
    values = {what: v for what, v, _share in rows}
    assert names == ["OTHER", "TEST"]
    assert values["Breakers"] == [2, 2]
    assert values["Breakers at 100% or more of breaking rating"] == [1.0, 1.0]   # breaker 2 has no published duty
    assert values["Demand groups above firm capacity"] == [1.0, 1.0]
    write(results, str(tmp_path / "out"), ("html", "csv", "md", "json"))
    assert "Areas side by side" in (tmp_path / "out" / "ltds-check.html").read_text(encoding="utf-8")
    assert (tmp_path / "out" / "areas-side-by-side.csv").read_text(encoding="utf-8-sig").startswith("measure,OTHER,TEST")
    assert "| Breakers | 2 | 2 |" in (tmp_path / "out" / "ltds-check.md").read_text(encoding="utf-8")


def test_one_area_has_no_side_by_side(demo):
    assert lc.side_by_side(demo) == ([], [])


def test_findings_say_where_they_are(tmp_path, demo):
    f = files()
    f["SCR.xml"] = f["SCR.xml"].replace(b">36.0<", b">60.0<")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    assert "Most are at: Alpha 33/11kV (1)." in by_code(lc.run_models(lc.load(str(tmp_path)))[0])["FL-001"].detail
    places = [e["substation"] for e in by_code(demo[1])["DUTY-B"].examples]
    assert len(places) == len(set(places)) > 1


# ---- demo network

def test_demo_network(demo):
    existing, future = demo
    assert existing.summary["licence_area"] == "DEMO"
    # Built from its own impedances, so the results must agree with them and every breaker must find its substation
    codes = by_code(existing)
    assert not {"FL-001", "FL-003", "FL-004", "TOPO-001", "TOPO-003", "REF-001", "TX-004", "TX-005"} & set(codes)
    assert {"DUTY-B", "CAP-001", "CAP-002", "SW-001", "SW-002", "TX-001", "LINE-003"} <= set(codes)
    assert all("/" in d.substation or "GSP" in d.substation for d in existing.duty)
    assert all(11.9 < t.z_percent < 26.1 for t in existing.transformers)
    assert future.changes.fault_levels
    assert future.changes.ratings and all(x["class"] == "PowerTransformer" and x["future"] == 38.0 for x in future.changes.ratings)
    assert not future.changes.added and not future.changes.removed


def test_demo_is_the_same_every_time():
    assert demo_zip()[100:5000] == demo_zip()[100:5000]


# ---- exports

def test_all_formats(demo, tmp_path):
    names = {pathlib.Path(p).name for p in write(demo, str(tmp_path), ("html", "json", "csv", "md"))}
    for table in ("switchgear-duty", "demand-headroom", "transformers", "lines", "fault-levels"):
        assert f"demo-existing-2026-10-15-{table}.csv" in names
    page = (tmp_path / "ltds-check.html").read_text(encoding="utf-8")
    assert "invented network" in page and page.count("<svg") == 8
    assert 'src="http' not in page and "@import" not in page   # the report never loads anything
    assert "| DUTY-B | Check |" in to_markdown(demo)


def test_csv_cells_cannot_become_formulas(mini_dir, tmp_path):
    p = mini_dir / "EQ.xml"
    p.write_bytes(p.read_bytes().replace(b">Breaker 1<", b">=cmd|'/c calc'!A1<"))
    write(lc.run_models(lc.load(str(mini_dir))), str(tmp_path / "out"), ("csv",))
    path = next((tmp_path / "out").glob("*switchgear-duty.csv"))
    rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    assert rows[0]["breaker"].startswith("'=cmd")


def test_browser_entry_point(mini_dir):
    r = browser_check(str(mini_dir))
    assert r["title"] == "TEST · existing · 2026-10-15 and 1 more"
    assert r["html"].startswith("<!DOCTYPE html>") and r["zip"][:2] == b"PK"


# ---- command line and errors

def test_cli_demo_and_glob(mini_nested_zip, tmp_path, capsys):
    assert main(["--demo", "-o", str(tmp_path / "a"), "--format", "md"]) == 0
    assert main([str(mini_nested_zip.parent / "*.zip"), "-o", str(tmp_path / "b")]) == 0  # cmd.exe doesn't expand *
    assert "Breaker" in capsys.readouterr().out


@pytest.mark.parametrize("name,data,message", [("bad.zip", b"nope", "can't read this zip"), ("bad.xml", b"<a>", "not valid XML"),
                                               ("notes.txt", b"hi", "expected a .zip")])
def test_unreadable_files_are_explained(tmp_path, capsys, name, data, message):
    (tmp_path / name).write_bytes(data)
    assert main([str(tmp_path / name), "-o", str(tmp_path / "out")]) == 2
    err = capsys.readouterr().err
    assert message in err and name in err


def test_missing_file_and_bad_format(tmp_path, capsys):
    assert main([str(tmp_path / "gone.zip")]) == 2
    assert "no such file" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--demo", "--format", "pdf"])


def test_nan_is_treated_as_missing(tmp_path):
    f = files()
    f["SCR.xml"] = f["SCR.xml"].replace(b">14.0<", b">NaN<")
    write_model(tmp_path, **{k[:-4]: v for k, v in f.items()})
    assert all(d.quantity == "making" for d in lc.run_models(lc.load(str(tmp_path)))[0].duty)


# ---- portal download helper

@pytest.fixture
def fetch():
    path = pathlib.Path(__file__).parent.parent / "tools" / "fetch_nged.py"
    spec = importlib.util.spec_from_file_location("fetch_nged", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_portal_refusal_is_reported_as_unavailable(fetch, monkeypatch, tmp_path, capsys):
    def refuse(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
    monkeypatch.delenv("NGED_API_TOKEN", raising=False)
    monkeypatch.setattr(fetch, "get", refuse)
    assert fetch.main("west-midlands", str(tmp_path / "a.zip")) == fetch.UNAVAILABLE
    assert "403 Forbidden. Try setting NGED_API_TOKEN" in capsys.readouterr().err


def test_portal_download(fetch, monkeypatch, tmp_path):
    listing = b'{"result": {"resources": [{"url": "https://x/ltds-cim-south-west.zip"}]}}'
    monkeypatch.setattr(fetch, "get", lambda url: io.BytesIO(listing if "package_show" in url else b"PK"))
    assert fetch.main("south-west", str(tmp_path / "a.zip")) == 0
    assert (tmp_path / "a.zip").read_bytes() == b"PK"
    assert fetch.main("south-wales", str(tmp_path / "b.zip")) == fetch.UNAVAILABLE


def test_token_is_not_sent_to_another_host(fetch):
    req = fetch.urllib.request.Request(f"https://{fetch.HOST}/a", headers={"Authorization": "secret"})
    redirect = fetch.KeepTokenPrivate().redirect_request
    assert redirect(req, None, 302, "", {}, "https://storage.example/a").get_header("Authorization") is None
    assert redirect(req, None, 302, "", {}, f"https://{fetch.HOST}/b").get_header("Authorization") == "secret"
