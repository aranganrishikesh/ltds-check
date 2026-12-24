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
from typing import IO, Iterator
from xml.parsers import expat

_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns# "  # expat joins namespace and name with a space
_ID, _ABOUT, _RESOURCE = _RDF + "ID", _RDF + "about", _RDF + "resource"

# Guards for untrusted archives
MAX_MEMBER_BYTES = 2_000_000_000
MAX_TOTAL_BYTES = 6_000_000_000
MAX_NESTING = 3


class LoadError(ValueError):
    """A file could not be read as LTDS CIM. The message names the file and says why."""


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
    _by_class: dict[str, list[str]] = field(default_factory=dict, repr=False, compare=False)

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

    def ids(self, cls: str) -> list[str]:
        """Ids of every object of a class. Indexed once, because every check asks for this."""
        if not self._by_class and self.classes:
            for oid, c in self.classes.items():
                self._by_class.setdefault(c, []).append(oid)
        return self._by_class.get(cls, [])

    def of(self, cls: str) -> Iterator[tuple[str, dict[str, str]]]:
        for oid in self.ids(cls):
            yield oid, self.attrs.get(oid, {})

    def count(self, cls: str) -> int:
        return len(self.ids(cls))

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


def _iter_xml(path: str) -> Iterator[tuple[str, IO[bytes]]]:
    """Yield (name, open binary file) for every .xml file under a folder, zip or file path."""
    if os.path.isdir(path):
        for root, dirs, files in os.walk(path):
            dirs.sort()
            for f in sorted(files):
                if f.lower().endswith((".xml", ".zip")):
                    yield from _iter_xml(os.path.join(root, f))
        return
    if not os.path.exists(path):
        raise LoadError(f"{path}: no such file or folder")
    low = path.lower()
    if low.endswith(".zip"):
        with open(path, "rb") as fh:
            yield from _iter_zip(fh, os.path.basename(path), 0, [0])
    elif low.endswith(".xml"):
        with open(path, "rb") as fh:
            yield os.path.basename(path), fh
    else:
        raise LoadError(f"{path}: expected a .zip, an .xml file or a folder")


def _iter_zip(fh: IO[bytes], label: str, depth: int, total: list[int]) -> Iterator[tuple[str, IO[bytes]]]:
    if depth > MAX_NESTING:
        raise LoadError(f"{label}: zip files nested more than {MAX_NESTING} deep")
    try:
        with zipfile.ZipFile(fh) as zf:
            for info in zf.infolist():
                low = info.filename.lower()
                if info.is_dir() or low.startswith("__macosx/") or not low.endswith((".zip", ".xml")):
                    continue
                name = f"{label}/{info.filename}"
                if info.file_size > MAX_MEMBER_BYTES:
                    raise LoadError(f"{name}: larger than {MAX_MEMBER_BYTES} bytes")
                total[0] += info.file_size
                if total[0] > MAX_TOTAL_BYTES:
                    raise LoadError(f"{label}: archive expands to more than {MAX_TOTAL_BYTES} bytes")
                if low.endswith(".zip"):
                    yield from _iter_zip(io.BytesIO(zf.read(info)), name, depth + 1, total)
                else:
                    with zf.open(info) as member:
                        yield name, member
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:  # damaged, odd compression, encrypted
        raise LoadError(f"{label}: can't read this zip file ({exc})") from exc


class _Reader:
    """Streams one RDF/XML file into (class, id, defined here?, attributes) records.

    Built on expat from the standard library: no dependency, constant memory per object, and
    entity declarations are refused, so there is nothing to expand or fetch.
    """

    def __init__(self, source: str) -> None:
        self.source = source
        self.objects: list[tuple[str, str, bool, dict[str, str]]] = []
        self.header: dict[str, str] | None = None
        self.is_rdf = True
        self._depth = 0
        self._attrs: dict[str, str] = {}
        self._key = ""
        self._resource: str | None = None
        self._text: list[str] = []
        self._local: dict[str, str] = {}  # qualified name -> local name, so repeated names share one string

    def parse(self, fh: IO[bytes]) -> "_Reader":
        p = expat.ParserCreate(namespace_separator=" ")
        p.buffer_text = True
        p.StartElementHandler = self._start
        p.EndElementHandler = self._end
        p.CharacterDataHandler = self._chars
        p.EntityDeclHandler = self._entity
        try:
            p.ParseFile(fh)
        except expat.ExpatError as exc:
            raise LoadError(f"{self.source}: not valid XML ({exc})") from exc
        except (zipfile.BadZipFile, EOFError) as exc:
            raise LoadError(f"{self.source}: damaged file ({exc})") from exc
        return self

    def _entity(self, *_args) -> None:
        raise LoadError(f"{self.source}: declares XML entities, which CIM files never need; refused")

    def _name(self, qualified: str) -> str:
        local = self._local.get(qualified)
        if local is None:
            local = self._local[qualified] = qualified.rsplit(" ", 1)[-1]
        return local

    def _start(self, name: str, attributes: dict[str, str]) -> None:
        self._depth += 1
        if self._depth == 1:
            self.is_rdf = self._name(name) == "RDF"
        elif self._depth == 2 and self.is_rdf:
            self._attrs = {}
            cls = self._name(name)
            if cls == "FullModel":
                if self.header is None:
                    self.header = self._attrs
                return
            rid = attributes.get(_ID)
            oid = _strip_id(rid or attributes.get(_ABOUT) or "")
            if oid:
                self.objects.append((cls, oid, rid is not None, self._attrs))
        elif self._depth == 3:
            self._key = self._name(name)
            self._resource = attributes.get(_RESOURCE)
            self._text = []

    def _chars(self, data: str) -> None:
        if self._depth == 3:
            self._text.append(data)

    def _end(self, _name: str) -> None:
        if self._depth == 3 and self.is_rdf:
            res = self._resource
            # References to other objects become ids; enumeration values stay as full URIs.
            value = "".join(self._text).strip() if res is None else res if res.startswith("http") else _strip_id(res)
            # Model.profile can repeat: keep the first
            if not (self._attrs is self.header and self._key in self._attrs):
                self._attrs[self._key] = value
        self._depth -= 1


def _read_header(raw: dict[str, str], source: str) -> Header:
    h = Header(source=source, profile_kind=_enum(raw.get("Model.profileKind", "")),
               model_kind=_enum(raw.get("FullModel.kind", "")), licence_area=_enum(raw.get("Model.licenceArea", "")),
               scenario_time=raw.get("Model.scenarioTime", ""), created=raw.get("Model.created", ""),
               description=raw.get("Model.description", ""), profile_uri=raw.get("Model.profile", ""))
    if not h.profile_kind and h.profile_uri:
        # Plain CGMES files have no gb:Model.profileKind; infer it from the profile URI.
        parts = h.profile_uri.rstrip("/").split("/")
        h.profile_kind = parts[-2] if len(parts) > 1 else h.profile_uri
    return h


def load(*paths: str) -> list[Model]:
    """Load every CIM XML file found under the given paths and return the models found."""
    models: dict[tuple[str, str, str], Model] = {}
    for path in paths:
        for name, fh in _iter_xml(os.fspath(path)):
            reader = _Reader(name).parse(fh)
            if not reader.is_rdf:
                continue
            header = _read_header(reader.header or {}, name)
            key = (header.licence_area, header.model_kind, header.scenario_time)
            model = models.setdefault(key, Model(key=key))
            model.headers.append(header)
            for cls, oid, defined, attrs in reader.objects:
                if defined:
                    model.classes[oid] = cls
                else:
                    model.classes.setdefault(oid, cls)
                known = model.attrs.get(oid)
                if known is None:
                    model.attrs[oid] = attrs
                else:
                    known.update(attrs)
    return sorted(models.values(), key=lambda m: (m.licence_area, m.kind != "existing", m.scenario_time))
