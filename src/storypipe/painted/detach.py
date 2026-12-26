"""Explicit pivot lookup, SVG part detach, and rig anchoring."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from .. import rigmotion as rm
from .geometry import _composed_to, _svg_parents, geometry_bbox


def explicit_pivot(rig: dict, view: str, outfit: str | None, name: str):
    """Manifest pivot wins over the computed centre. Outfit layer pivot, then rig detach_pivots, then a joint pivot."""
    if outfit:
        vs = ((((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(view) or {})
        for lay in vs.get("add") or []:
            if lay.get("name") == name and isinstance(lay.get("pivot"), (list, tuple)) and len(lay["pivot"]) == 2:
                return float(lay["pivot"][0]), float(lay["pivot"][1])
    piv = ((rig.get("detach_pivots") or {}).get(view) or {}).get(name)
    if isinstance(piv, (list, tuple)) and len(piv) == 2:
        return float(piv[0]), float(piv[1])
    joint = ((rig.get("skeleton") or {}).get("joints") or {}).get(name) or {}
    jp = joint.get("pivot")
    if isinstance(jp, dict):
        jp = jp.get(view)
    if isinstance(jp, (list, tuple)) and len(jp) == 2:
        return float(jp[0]), float(jp[1])
    return None


def _local_pivot(el, override=None) -> tuple[float, float]:
    if override is not None:
        return float(override[0]), float(override[1])
    box = geometry_bbox(el)
    if box is None:
        return 0.0, 0.0
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def apply_svg_detach(group, prefix: str, flight: dict, rig: dict | None = None, view: str = "front",
                     outfit: str | None = None, worn_override: dict | None = None) -> None:
    """Lift detached SVG parts / outfit layers out of the posed tree and fly them in rig space.

    Until detach the part stays in the tree and follows the body. dx=dy=0 keeps the worn position.
    Opacity at or below 0.02 hides the part. Unused when flight is empty.
    """
    if not flight:
        return
    by_id = {e.get("id"): e for e in group.iter() if e.get("id")}
    for name, xf in flight.items():
        detach_w = float(xf.get("detach") or 0.0)
        if detach_w <= 0:
            continue
        el = by_id.get(f"{prefix}_outfit_{name}")
        if el is None:
            el = by_id.get(f"{prefix}_{name}")
        if el is None:
            continue
        opacity = float(xf.get("opacity", 1))
        parents = _svg_parents(group)
        parent = parents.get(el)
        if parent is None:
            continue
        if opacity <= 0.02:
            parent.remove(el)
            continue
        worn = (worn_override or {}).get(name) or _composed_to(el, group)
        px, py = _local_pivot(el, explicit_pivot(rig or {}, view, outfit, name))
        wx, wy = rm.apply(worn, px, py)
        fly = rm.mul(rm.T(float(xf["dx"]) * detach_w, float(xf["dy"]) * detach_w),
                     rm.mul(rm.R(float(xf["rot"]) * detach_w, wx, wy),
                            rm.S(1.0 + (float(xf["sx"]) - 1.0) * detach_w,
                                 1.0 + (float(xf["sy"]) - 1.0) * detach_w, wx, wy)))
        parent.remove(el)
        # The element still applies its own transform, so the wrapper carries worn pose plus flight without it.
        own = rm.parse_transform(el.get("transform"))
        wrapper_m = rm.mul(rm.mul(fly, worn), rm.inv(own))
        ns = el.tag.rsplit("}", 1)[0] + "}" if el.tag.startswith("{") else ""
        wrap = ET.Element(f"{ns}g", {"transform": rm.svg(wrapper_m), "opacity": f"{max(0.0, min(1.0, opacity)):.3f}",
                                     "id": f"{prefix}_detached_{name}"})
        wrap.append(el)
        group.append(wrap)


def anchor_rig(resolved: dict, rig: dict, view: str, anchor: str) -> tuple[float, float] | None:
    anchors = rig.get("anchors") or {}
    spec = anchors.get(anchor) or {}
    part = spec.get("part")
    at = (spec.get("at") or {}).get(view) or spec.get("at")
    if part and part in resolved and isinstance(at, (list, tuple)):
        x, y = rm.apply(resolved[part]["matrix"], float(at[0]), float(at[1]))
        return x, y
    if anchor in resolved:
        px, py = resolved[anchor]["pivot_world"]
        return px, py
    return None
