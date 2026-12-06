"""Try loading LTDS CIM files with pandapower's CGMES converter and report what happens.

Usage: python tools/pandapower_check.py path/to/area.zip
Needs: pip install "pandapower[converter]"
"""
import os
import sys
import tempfile
import traceback
import zipfile


def xml_sets(path, workdir):
    """Extract nested zips and return folders that contain an EQ.xml."""
    def extract(zpath, dest):
        with zipfile.ZipFile(zpath) as z:
            z.extractall(dest)
        for root, _d, files in os.walk(dest):
            for f in files:
                if f.lower().endswith(".zip"):
                    inner = os.path.join(root, f)
                    extract(inner, inner[:-4])
    extract(path, workdir)
    return sorted({root for root, _d, files in os.walk(workdir) if "EQ.xml" in files})


def main(path):
    from pandapower.converter.cim import from_cim as cim2pp

    with tempfile.TemporaryDirectory() as tmp:
        for folder in xml_sets(path, tmp):
            files = [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".xml")]
            print(f"\n== {os.path.relpath(folder, tmp)}: {', '.join(os.path.basename(f) for f in files)}")
            try:
                net = cim2pp.from_cim(file_list=files, cgmes_version="3.0", ignore_errors=True)
                print(f"   loaded: {len(net.bus)} buses, {len(net.line)} lines, {len(net.trafo)} 2-winding and "
                      f"{len(net.trafo3w)} 3-winding transformers, {len(net.switch)} switches, {len(net.ext_grid)} external grids")
            except Exception:
                print("   FAILED:")
                traceback.print_exc(limit=3)


if __name__ == "__main__":
    main(sys.argv[1])
