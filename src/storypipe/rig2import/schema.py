"""Rig2 constants, path safety, and SVG part lookup."""
from __future__ import annotations

import xml.etree.ElementTree as ET
import json
import re
from ..errors import StoryPipeError
from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException
from pathlib import Path


RIG2_SCHEMA = "katulu.rig2.rig.v0"
VIEW_MAP = {
    "front": "front",
    "three_quarter_right": "three_quarter_right",
    "three_quarter_left": "three_quarter_left",
    "profile_left": "profile_left",
    "profile_right": "profile_right",
    "back": "back",
    "back_three_quarter_right": "back_three_quarter_right",
    "back_three_quarter_left": "back_three_quarter_left",
}
# Anatomical draw order (back → front). Variants / flex drawings are NOT base layers.
DEFAULT_LAYER = [
    "coat_skirt_back", "thigh_l", "shin_l", "foot_l", "thigh_r", "shin_r", "foot_r",
    "upper_arm_l", "chest", "neck", "head", "jaw",
    "coat_skirt_front_l", "coat_skirt_front_r",
    "upper_arm_r", "fore_arm_r", "hand_r", "fore_arm_l", "hand_l", "earring",
]
# Stems that must never be auto-added to the base layer from a directory listing.
VARIANT_STEMS = re.compile(
    r"^(head_easy|mouth_easy|leg_flex|arm_pointcam|coat_skirt_front_seated|collar_back|"
    r".*_flex\d+|_wide|_impact|_smear)"
)
JOINT_TO_PART = {
    "root": "root", "chest": "chest", "neck": "neck", "head": "head",
    "upper_arm_r": "upper_arm_r", "fore_arm_r": "fore_arm_r", "hand_r": "hand_r",
    "upper_arm_l": "upper_arm_l", "fore_arm_l": "fore_arm_l", "hand_l": "hand_l",
    "thigh_r": "thigh_r", "shin_r": "shin_r", "foot_r": "foot_r",
    "thigh_l": "thigh_l", "shin_l": "shin_l", "foot_l": "foot_l",
    "coat_skirt_front_r": "coat_skirt_front_r", "coat_skirt_front_l": "coat_skirt_front_l",
    "coat_skirt_back": "coat_skirt_back", "earring": "earring", "jaw": "jaw",
}
PIVOT_KEY = {
    "head": "J01_head", "neck": "J02_neck_base",
    "upper_arm_r": "J03_shoulder_r", "upper_arm_l": "J03_shoulder_l",
    "fore_arm_r": "J04_elbow_r", "fore_arm_l": "J04_elbow_l",
    "hand_r": "J05_wrist_r", "hand_l": "J05_wrist_l",
    "root": "J07_root",
    "thigh_r": "J08_hip_r", "thigh_l": "J08_hip_l",
    "shin_r": "J09_knee_r", "shin_l": "J09_knee_l",
    "foot_r": "J10_ankle_r", "foot_l": "J10_ankle_l",
    "earring": "J14_earring",
}
# Shared L/R art: stem without side → register as that side; mirror opposite when only one file exists.
SHARED_SIDE_STEMS = {
    "upper_arm_r": "upper_arm", "upper_arm_l": "upper_arm",
    "fore_arm_r": "fore_arm", "fore_arm_l": "fore_arm",
    "hand_r": "hand", "hand_l": "hand",
}
LEG_PARTS = {"thigh_r", "thigh_l", "shin_r", "shin_l", "foot_r", "foot_l"}


def load_rig2(path: Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != RIG2_SCHEMA:
        raise StoryPipeError("IMPORT_FORMAT", f"expected schema {RIG2_SCHEMA}, got {doc.get('schema')!r}")
    return doc


def _safe_rel(rig_dir: Path, rel: str) -> Path | None:
    """Resolve rel under rig_dir; reject path escape."""
    rig_dir = Path(rig_dir).resolve()
    p = (rig_dir / rel).resolve()
    try:
        p.relative_to(rig_dir)
    except ValueError:
        return None
    return p if p.is_file() else None


def _rewrite_ids(markup: str, prefix: str) -> str:
    """Make nested SVG ids unique under the part group (id=\"x\" → id=\"{prefix}__x\")."""
    def repl(m):
        return f'{m.group(1)}="{prefix}__{m.group(2)}"'
    return re.sub(r'\b(id)=\"([^\"]+)\"', repl, markup)


def _inner_markup(svg_path: Path, id_prefix: str | None = None) -> str:
    try:
        root = DET.parse(svg_path).getroot()
    except (ET.ParseError, DefusedXmlException) as e:
        raise StoryPipeError("UNSAFE_SVG", f"{svg_path.name}: XML parse error {e}")
    parts = []
    for c in list(root):
        parts.append(ET.tostring(c, encoding="unicode"))
    body = "".join(parts)
    if id_prefix:
        body = _rewrite_ids(body, id_prefix)
    return body


def _part_aliases(part: str) -> list[str]:
    """Exact part stem first; shared L/R arm/hand stems without side. Never alias legs→full flex or jaw→head."""
    aliases = [part]
    shared = SHARED_SIDE_STEMS.get(part)
    if shared:
        aliases.append(shared)
    return aliases


def _part_file(rig_dir: Path, view: str, part: str, files: list[str], outfit: str | None = None) -> tuple[Path | None, bool]:
    """Return (path, mirrored). mirrored=True when left side reuses right/shared art (or vice versa via stem)."""
    stems = _part_aliases(part)
    candidates = []
    for stem in stems:
        candidates.append(f"{view}/{stem}.svg")
        if outfit:
            candidates.append(f"{outfit}/{view}/{stem}.svg")
        for od in ("labcoat", "turtleneck", "jacket", "outfits/labcoat", "outfits/turtleneck", "outfits/jacket"):
            candidates.append(f"{od}/{view}/{stem}.svg")
    for rel in candidates:
        p = _safe_rel(rig_dir, rel)
        if p is not None:
            mirrored = part.endswith("_l") and p.stem in ("upper_arm", "fore_arm", "hand",
                                                           "upper_arm_r", "fore_arm_r", "hand_r")
            return p, mirrored
    for f in files:
        for stem in stems:
            if f.endswith(f"/{view}/{stem}.svg") or f == f"{view}/{stem}.svg":
                p = _safe_rel(rig_dir, f)
                if p is not None:
                    mirrored = part.endswith("_l") and p.stem in ("upper_arm", "fore_arm", "hand",
                                                                   "upper_arm_r", "fore_arm_r", "hand_r")
                    return p, mirrored
    return None, False


def _svg_nonempty(path: Path) -> bool:
    """True if the SVG has drawable content (not an empty placeholder)."""
    try:
        root = DET.parse(path).getroot()
    except (ET.ParseError, DefusedXmlException):
        return False
    for e in root.iter():
        tag = e.tag.split("}")[-1]
        if tag in ("path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "image", "use", "text"):
            return True
        if tag == "g" and list(e):
            # nested content checked by iter
            continue
    return False
