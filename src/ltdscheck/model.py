"""Load GB LTDS CIM (CGMES-style RDF/XML) files into a simple in-memory model.

Accepts a folder, a .zip (nested .zip files are opened in memory), or individual .xml files.
Files are grouped into one model per (licence area, model kind, scenario time), and the
profiles of a group (EQ, SC, SCR, SYSCAP, ...) are merged by object id.
"""
from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass, field
from typing import Iterator

from lxml import etree

RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"

# Guards for untrusted archives
MAX_MEMBER_BYTES = 2_000_000_000
MAX_TOTAL_BYTES = 6_000_000_000
MAX_NESTING = 3

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_comments=True)


@dataclass
class Header:
    source: str
    profile_kind: str = ""
    model_kind: str = ""
    licence_area: str = ""
    scenario_time: str = ""
    created: str = ""
    description: str = ""
    profile_uri: str = ""


@dataclass
class Model:
    """One network model: every profile that shares licence area, kind and scenario time."""

    key: tuple[str, str, str]
    headers: list[Header] = field(default_factory=list)
    classes: dict[str, str] = field(default_factory=dict)        # id -> class name
    attrs: dict[str, dict[str, str]] = field(default_factory=dict)  # id -> {attribute: value}

    @property
    def licence_area(self) -> str:
        return self.key[0]

    @property
    def kind(self) -> str:
        return self.key[1]

    @property
    def scenario_time(self) -> str:
        return self.key[2]

    @property
    def profiles(self) -> list[str]:
        return sorted({h.profile_kind for h in self.headers})

    def has_profile(self, kind: str) -> bool:
        return kind in self.profiles

    def of(self, cls: str) -> Iterator[tuple[str, dict[str, str]]]:
        for oid, c in self.classes.items():
            if c == cls:
                yield oid, self.attrs.get(oid, {})

    def count(self, cls: str) -> int:
        return sum(1 for c in self.classes.values() if c == cls)

    def name(self, oid: str | None) -> str:
        if not oid:
            return ""
        return self.attrs.get(oid, {}).get("IdentifiedObject.name", oid)

    def get(self, oid: str | None) -> dict[str, str]:
        return self.attrs.get(oid or "", {})

    @property
    def label(self) -> str:
        area, kind, when = self.key
        return f"{area or 'unknown area'} · {kind or 'unknown kind'} · {when[:10] or 'unknown date'}"


def _strip_id(value: str) -> str:
    value = value.split("#")[-1]
    if value.startswith("urn:uuid:"):
        value = value[9:]
    return value[1:] if value.startswith("_") else value


def _enum(value: str) -> str:
    """'http://...#FullModelKind.existing' -> 'existing'."""
    return value.split("#")[-1].split(".")[-1] if value else ""


def _iter_xml(path: str) -> Iterator[tuple[str, bytes]]:
    """Yield (name, bytes) for every .xml file under a folder, zip or file path."""
    if os.path.isdir(path):
        for root, _dirs, files in os.walk(path):
            for f in sorted(files):
                full = os.path.join(root, f)
                if f.lower().endswith((".xml", ".zip")):
                    yield from _iter_xml(full)
        return
    if path.lower().endswith(".zip"):
        with open(path, "rb") as fh:
            yield from _iter_zip(fh.read(), os.path.basename(path), 0, [0])
        return
    if path.lower().endswith(".xml"):
        with open(path, "rb") as fh:
            yield os.path.basename(path), fh.read()


def _iter_zip(data: bytes, label: str, depth: int, total: list[int]) -> Iterator[tuple[str, bytes]]:
    if depth > MAX_NESTING:
        raise ValueError(f"{label}: zip files nested more than {MAX_NESTING} deep")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(f"{label}/{info.filename}: member larger than {MAX_MEMBER_BYTES} bytes")
            total[0] += info.file_size
            if total[0] > MAX_TOTAL_BYTES:
                raise ValueError(f"{label}: archive expands to more than {MAX_TOTAL_BYTES} bytes")
            name = f"{label}/{info.filename}"
            low = info.filename.lower()
            if low.endswith(".zip"):
                yield from _iter_zip(zf.read(info), name, depth + 1, total)
            elif low.endswith(".xml"):
                yield name, zf.read(info)


def _read_header(root, source: str) -> Header:
    h = Header(source=source)
    for el in root:
        if etree.QName(el).localname != "FullModel":
            continue
        for c in el:
            k = etree.QName(c).localname
            v = c.get(RDF + "resource") or (c.text or "").strip()
            if k == "Model.profileKind":
                h.profile_kind = _enum(v)
            elif k == "FullModel.kind":
                h.model_kind = _enum(v)
            elif k == "Model.licenceArea":
                h.licence_area = _enum(v)
            elif k == "Model.scenarioTime":
                h.scenario_time = v
            elif k == "Model.created":
                h.created = v
            elif k == "Model.description":
                h.description = v
            elif k == "Model.profile" and not h.profile_uri:
                h.profile_uri = v
        break
    if not h.profile_kind and h.profile_uri:
        # Plain CGMES files have no gb:Model.profileKind; infer it from the profile URI.
        h.profile_kind = h.profile_uri.rstrip("/").split("/")[-2] if "/" in h.profile_uri else h.profile_uri
    return h


def load(*paths: str) -> list[Model]:
    """Load every CIM XML file found under the given paths and return the models found."""
    models: dict[tuple[str, str, str], Model] = {}
    for path in paths:
        for name, data in _iter_xml(path):
            root = etree.parse(io.BytesIO(data), _PARSER).getroot()
            if etree.QName(root).localname != "RDF":
                continue
            header = _read_header(root, name)
            key = (header.licence_area, header.model_kind, header.scenario_time)
            model = models.setdefault(key, Model(key=key))
            model.headers.append(header)
            _merge(model, root)
    return sorted(models.values(), key=lambda m: (m.kind != "existing", m.key))


def _merge(model: Model, root) -> None:
    for el in root:
        cls = etree.QName(el).localname
        if cls == "FullModel":
            continue
        rid = el.get(RDF + "ID")
        about = el.get(RDF + "about")
        oid = _strip_id(rid or about or "")
        if not oid:
            continue
        if rid:
            model.classes[oid] = cls
        else:
            model.classes.setdefault(oid, cls)
        attrs = model.attrs.setdefault(oid, {})
        for c in el:
            k = etree.QName(c).localname
            res = c.get(RDF + "resource")
            attrs[k] = _strip_id(res) if res is not None and "#" in res and not res.startswith("http") else (
                res if res is not None else (c.text or "").strip()
            )
