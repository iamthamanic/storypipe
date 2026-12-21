"""Profile-driven articulated human rig construction. Inputs use canvas coordinates."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
import re
from dataclasses import dataclass

from .svgkit import f, svgdoc
from .svgsafe import sanitize_text
from .util import SAFE_ID


@dataclass(frozen=True)
class HumanSpec:
    rig_id: str
    skin: str
    skin_shade: str
    hair_color: str
    hair_shade: str
    hair_highlight: str
    hair_style: str
    top_style: str
    top_color: str
    top_shade: str
    shirt_color: str
    tie_color: str | None
    cuff_color: str
    show_shirt_cuff: bool
    trouser_color: str
    shoe_color: str
    glasses: str | None
    glasses_color: str
    shoulder_scale: float
    waist_scale: float
    body_shape: str
    chest_badge: bool

    def __post_init__(self):
        if not SAFE_ID.fullmatch(self.rig_id):
            raise ValueError("invalid rig identifier")
        for value in (self.waist_scale, self.shoulder_scale):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("invalid body scale")
        for name, value in vars(self).items():
            if name == "tie_color" and value is None:
                continue
            if name.endswith(("_color", "_shade", "_highlight")) or name == "skin":
                if not re.fullmatch(r"#[a-fA-F0-9]{6}", value):
                    raise ValueError(f"invalid {name}")


def pivots(spec, geometry, head_offset):
    """Project shoulders per view, preserving joint-by-joint rounding."""
    result = {}
    for view, layout in geometry["views"].items():
        row = {key: list(geometry[key]) for key in ("pelvis", "neck")}
        x, y = layout["face"]
        row["face"] = [x, y + head_offset]
        for side, sign in (("r", -1), ("l", 1)):
            base, distance = layout[side]
            x = base + distance * spec.shoulder_scale
            y = geometry["shoulder_y"]
            row["upper_arm_" + side] = [round(x, 2), y]
            for key in ("fore_arm", "hand", "anchor"):
                dx, dy = geometry[key]
                x, y = round(x + sign * dx, 2), round(y + dy, 2)
                row[key + "_" + side] = [x, y]
        result[view] = row
    return result


def adapt_part(text, *, palette, widths, source, target, scale, viewbox):
    """Recolour and rescale an existing part about its source joint."""
    root = sanitize_text(text, "source part")
    if root.tag.split("}")[-1] != "svg" or not math.isfinite(scale) or scale <= 0:
        raise ValueError("invalid source or scale")
    if not text.lstrip().startswith("<svg"):
        # Normalise prefixed roots and XML declarations without rewriting plain SVG.
        text = ET.tostring(root, encoding="unicode")
    for colour, replacement in palette.items():
        if not all(re.fullmatch(r"#[a-fA-F0-9]{6}", c) for c in (colour, replacement)):
            raise ValueError("invalid palette")
        text = re.sub(colour, replacement, text, flags=re.IGNORECASE)
    def adjust(match):
        if int(match[1]) in widths["whole"]:
            return f'stroke-width="{f(widths["value"])}"'
        return match[0]
    text = re.sub(r'stroke-width="([0-9]+)[.][0-9]+"', adjust, text)
    match = re.fullmatch(r"\s*<svg[^>]*>(.*)</svg>\s*", text, re.S)
    if not match or not match[1].strip():
        raise ValueError("expected nonempty SVG")
    x, y = source
    tx, ty = target
    transform = f"translate({f(tx)} {f(ty)}) scale({f(scale)}) translate({f(-x)} {f(-y)})"
    return svgdoc([f'<g transform="{transform}">{match[1]}</g>'], viewbox)


def assemble(parts, order, head_offset, viewbox):
    """Compose the supplied layer order, retaining the IDs used by the animator."""
    if len(order) != len(parts) or set(order) != set(parts):
        raise ValueError("each layer must appear exactly once")
    layers = []
    for key in order:
        if not SAFE_ID.fullmatch(key):
            raise ValueError("invalid layer identifier")
        body = "".join(parts[key])
        if key == "head":
            body = f'<g id="head_art" transform="translate(0 {f(head_offset)})">{body}</g>'
        layers.append(f'<g id="{key}">{body}</g>')
    return svgdoc(layers, viewbox)


def candidate_library(source, destination):
    """Create a fresh patch directory without writing into the source library."""
    source = source.resolve(strict=True)
    destination = destination.resolve()
    if destination.is_relative_to(source):
        raise ValueError("output must be outside the source library")
    destination.mkdir(parents=True, exist_ok=False)
    library = destination / "library"
    library.mkdir()
    return library
