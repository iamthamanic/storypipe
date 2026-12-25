"""SVG sanitisation and id-prefixed part merging (no scripts, no external refs, no raster images)."""
from __future__ import annotations

import copy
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


def sanitize_text(raw: str, name: str):
    low = raw.lower()
    for s in FORBIDDEN:
        if s in low:
            raise StoryPipeError("UNSAFE_SVG", f"{name}: forbidden construct {s!r}")
    try:
        el = DET.fromstring(raw)
    except (ET.ParseError, DefusedXmlException) as e:
        raise StoryPipeError("UNSAFE_SVG", f"{name}: XML parse error {e}")
    for node in el.iter():
        for key, val in node.attrib.items():
            k = key.split("}")[-1].lower()
            if k.startswith("on") or (k == "href" and not val.startswith("#")) or ("url(" in val and "url(#" not in val):
                raise StoryPipeError("UNSAFE_SVG", f"{name}: unsafe attribute {k}")
    return el


@lru_cache(maxsize=4096)
def _parse(path: str, mtime_ns: int):
    raw = Path(path).read_text(encoding="utf-8")
    return sanitize_text(raw, Path(path).name)


def read_svg(path: Path) -> ET.Element:
    p = Path(path)
    if not p.is_file():
        raise StoryPipeError("ASSET_MISSING", f"SVG file missing: {p}")
    return _parse(str(p), p.stat().st_mtime_ns)


def svg_ids(path: Path) -> set[str]:
    return {n.get("id") for n in read_svg(path).iter() if n.get("id")}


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
