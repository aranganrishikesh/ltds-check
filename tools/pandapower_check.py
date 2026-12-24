"""Try loading LTDS CIM files with pandapower's LTDS converter and report what happens.

Usage: python tools/pandapower_check.py path/to/area.zip
Needs: pip install "pandapower[converter]"
"""
import os
import sys
import tempfile
import traceback
import zipfile


def xml_sets(path, workdir):
    """Extract nested zips and return {folder: its .xml files} for folders with an equipment profile."""
    def extract(zpath, dest):
        with zipfile.ZipFile(zpath) as z:
            z.extractall(dest)
        for root, _d, files in list(os.walk(dest)):
            for f in files:
                if f.lower().endswith(".zip"):
                    inner = os.path.join(root, f)
                    extract(inner, inner[:-4])
    extract(path, workdir)
    sets = {}
    for root, _d, files in os.walk(workdir):
        xml = sorted(f for f in files if f.lower().endswith(".xml"))
        # One model per prefix, so existing_EQ.xml and future_EQ.xml in one folder stay apart
        for eq in (f for f in xml if f.upper().endswith("EQ.XML")):
            prefix = eq[:-6]
            sets[os.path.join(root, prefix)] = [os.path.join(root, f) for f in xml if f.startswith(prefix) and "_" not in f[len(prefix):]]
    return sets


def main(path):
    from pandapower.converter.cim import from_cim as cim2pp

    with tempfile.TemporaryDirectory() as tmp:
        for folder, files in sorted(xml_sets(path, tmp).items()):
            print(f"\n== {os.path.relpath(folder, tmp)}: {', '.join(os.path.basename(f) for f in files)}")
            try:
                net = cim2pp.from_cim(file_list=files, cgmes_version="ltds", create_tap_controller=False,
                                      ignore_errors=True)
                print(f"   loaded: {len(net.bus)} buses, {len(net.line)} lines, {len(net.trafo)} 2-winding and "
                      f"{len(net.trafo3w)} 3-winding transformers, {len(net.switch)} switches, {len(net.ext_grid)} external grids")
            except Exception:
                print("   FAILED:")
                traceback.print_exc(limit=3)


if __name__ == "__main__":
    main(sys.argv[1])
