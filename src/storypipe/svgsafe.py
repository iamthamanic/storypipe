"""SVG sanitisation and id-prefixed part merging (no scripts, no external refs, no raster images)."""
from __future__ import annotations

import copy
import hashlib
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException

from .errors import StoryPipeError

NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
FORBIDDEN = ("<!doctype", "<!entity", "<script", "<foreignobject", "<image", "javascript:", "<animate", "<set ", "@import")


def tag(x):
    return f"{{{NS}}}{x}"


def _sanitize_and_ids(raw: str, name: str, *, collect_ids: bool) -> tuple[ET.Element, frozenset[str]]:
    low = raw.lower()
    for s in FORBIDDEN:
        if s in low:
            raise StoryPipeError("UNSAFE_SVG", f"{name}: forbidden construct {s!r}")
    try:
        el = DET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException) as e:
        raise StoryPipeError("UNSAFE_SVG", f"{name}: XML parse error {e}")
    has_url = "url(" in low
    has_href = "href" in low
    ids: list[str] = []
    for node in el.iter():
        attrib = node.attrib
        if not attrib:
            continue
        if collect_ids:
            nid = attrib.get("id")
            if nid:
                ids.append(nid)
        for key, val in attrib.items():
            if "}" in key:
                k = key.rsplit("}", 1)[-1].lower()
            elif key[0] in ("o", "O") or (has_href and ("h" in key or "H" in key)) or (has_url and "url(" in val):
                k = key.lower()
            else:
                continue
            if (k.startswith("on")
                    or (k == "href" and not val.startswith("#"))
                    or ("url(" in val and "url(#" not in val)):
                raise StoryPipeError("UNSAFE_SVG", f"{name}: unsafe attribute {k}")
    return el, frozenset(ids) if collect_ids else frozenset()


def sanitize_text(raw: str, name: str) -> ET.Element:
    return _sanitize_and_ids(raw, name, collect_ids=False)[0]


@lru_cache(maxsize=32768)
def _parse(path: str, mtime_ns: int):
    raw = Path(path).read_text(encoding="utf-8")
    return sanitize_text(raw, Path(path).name)


@lru_cache(maxsize=32768)
def _svg_ids_for(path: str, mtime_ns: int) -> frozenset[str]:
    return frozenset(n.get("id") for n in _parse(path, mtime_ns).iter() if n.get("id"))


@lru_cache(maxsize=32768)
def _inspect_svg(path: str, mtime_ns: int, size: int) -> tuple[str, frozenset[str]]:
    del size  # part of cache key to detect same-mtime replacements
    p = Path(path)
    data = p.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise StoryPipeError("UNSAFE_SVG", f"{p.name}: invalid UTF-8 ({e})") from None
    _, ids = _sanitize_and_ids(raw, p.name, collect_ids=True)
    return h, ids


def inspect_svg_bytes(data: bytes, name: str) -> frozenset[str]:
    """Validate pre-read SVG bytes and collect element IDs in a single XML pass."""
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise StoryPipeError("UNSAFE_SVG", f"{name}: invalid UTF-8 ({e})") from None
    _, ids = _sanitize_and_ids(raw, name, collect_ids=True)
    return ids


def inspect_svg_file(path: Path, *, mtime_ns: int | None = None, size: int | None = None) -> tuple[str, frozenset[str]]:
    """Single-pass read: validate SVG safety, hash bytes, and collect element IDs."""
    p = Path(path)
    if mtime_ns is None or size is None:
        try:
            st = p.stat()
        except OSError:
            raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}") from None
        if not p.is_file():
            raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}")
        mtime_ns, size = st.st_mtime_ns, st.st_size
    return _inspect_svg(str(p), mtime_ns, size)


def read_svg(path: Path) -> ET.Element:
    p = Path(path)
    if not p.is_file():
        raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}")
    return _parse(str(p), p.stat().st_mtime_ns)


def svg_ids(path: Path) -> set[str]:
    p = Path(path)
    if not p.is_file():
        raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}")
    return set(_svg_ids_for(str(p), p.stat().st_mtime_ns))


def append_parts(group: ET.Element, path: Path, prefix: str):
    """Append children of an SVG file into group, prefixing ids/refs to avoid collisions."""
    nodes = [copy.deepcopy(n) for n in read_svg(path)]
    ids = {}
    for n in nodes:
        for d in n.iter():
            if "id" in d.attrib:
                ids[d.attrib["id"]] = prefix + "_" + d.attrib["id"]
    for n in nodes:
        for d in n.iter():
            for k, v in list(d.attrib.items()):
                if k == "id":
                    d.set(k, ids[v])
                elif ids and ("#" in v):
                    for old, new in ids.items():
                        v = v.replace("url(#" + old + ")", "url(#" + new + ")")
                        v = "#" + new if v == "#" + old else v
                    d.set(k, v)
        group.append(n)
