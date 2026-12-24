"""Named output regions and the dividing seam (E5). Absent layout = full-frame legacy compose."""
from __future__ import annotations

from ..errors import StoryPipeError

DEFAULT_SEAM_COLOR = "#E6B84C"


def _rect(reg: dict, name: str) -> dict:
    try:
        x, y, w, h = int(reg["x"]), int(reg["y"]), int(reg["w"]), int(reg["h"])
    except (KeyError, TypeError, ValueError) as e:
        raise StoryPipeError("LAYOUT_INVALID", f"layout region '{name}' needs integer x,y,w,h") from e
    if w <= 0 or h <= 0:
        raise StoryPipeError("LAYOUT_INVALID", f"layout region '{name}' has non-positive size")
    kind = reg.get("kind") or "cartoon"
    if kind not in ("cartoon", "source_video"):
        raise StoryPipeError("LAYOUT_INVALID", f"layout region '{name}': kind must be cartoon or source_video")
    return {"id": name, "x": x, "y": y, "w": w, "h": h, "kind": kind}


def load_layout(project) -> dict:
    raw = project.data.get("layout") or {}
    regions_in = raw.get("regions") or {}
    if not regions_in:
        raise StoryPipeError("LAYOUT_MISSING", "splitscreen layout.regions is required when the feature is enabled",
                             stage="validate")
    regions = {name: _rect(reg, name) for name, reg in regions_in.items()}
    kinds = {r["kind"] for r in regions.values()}
    if "cartoon" not in kinds:
        raise StoryPipeError("LAYOUT_INVALID", "layout needs a cartoon region", stage="validate")
    W, H = int(project.fmt["width"]), int(project.fmt["height"])
    items = list(regions.values())
    for i, a in enumerate(items):
        if a["x"] < 0 or a["y"] < 0 or a["x"] + a["w"] > W or a["y"] + a["h"] > H:
            raise StoryPipeError("LAYOUT_INVALID", f"region '{a['id']}' is outside the {W}x{H} frame", stage="validate")
        for b in items[i + 1:]:
            overlap = not (a["x"] + a["w"] <= b["x"] or b["x"] + b["w"] <= a["x"]
                           or a["y"] + a["h"] <= b["y"] or b["y"] + b["h"] <= a["y"])
            if overlap:
                raise StoryPipeError("LAYOUT_INVALID", f"regions '{a['id']}' and '{b['id']}' overlap", stage="validate")
    seam = None
    if raw.get("seam"):
        s = raw["seam"]
        seam = {"y": int(s["y"]), "height": int(s.get("height", 4)),
                "color": s.get("color") or DEFAULT_SEAM_COLOR}
        if seam["height"] <= 0:
            raise StoryPipeError("LAYOUT_INVALID", "seam height must be positive", stage="validate")
    cartoon = next(r for r in regions.values() if r["kind"] == "cartoon")
    src_reg = next((regions_in[n] for n, r in regions.items() if r["kind"] == "cartoon"), {})
    if src_reg.get("canvas"):
        cartoon["canvas"] = [int(src_reg["canvas"][0]), int(src_reg["canvas"][1])]
    return {"id": raw.get("id") or "split", "regions": regions, "seam": seam,
            "width": W, "height": H}


def scale_layout(layout: dict, scale: float) -> dict:
    if scale == 1.0:
        return layout
    regions = {}
    for name, r in layout["regions"].items():
        regions[name] = {**r, "x": int(round(r["x"] * scale)), "y": int(round(r["y"] * scale)),
                         "w": max(1, int(round(r["w"] * scale))), "h": max(1, int(round(r["h"] * scale)))}
        if r.get("canvas"):
            regions[name]["canvas"] = [max(1, int(round(r["canvas"][0] * scale))), max(1, int(round(r["canvas"][1] * scale)))]
    seam = None
    if layout.get("seam"):
        s = layout["seam"]
        seam = {**s, "y": int(round(s["y"] * scale)), "height": max(1, int(round(s["height"] * scale)))}
    return {**layout, "regions": regions, "seam": seam,
            "width": int(round(layout["width"] * scale)), "height": int(round(layout["height"] * scale))}


def region_of(layout: dict, kind: str) -> dict:
    for r in layout["regions"].values():
        if r["kind"] == kind:
            return r
    raise StoryPipeError("LAYOUT_INVALID", f"layout has no {kind} region", stage="render")


def parse_color(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) != 6:
        raise StoryPipeError("LAYOUT_INVALID", f"bad colour {color!r}")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
