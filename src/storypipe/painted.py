"""Painted PNG part rigs: named parts with pivot, parent, draw order and per-part transforms.

SVG skeleton rigs are unchanged. A rig opts in with `painted_parts.<view>.<part>`:
`{art, pivot:[x,y], at:[x,y], parent?, z?, opacity?, detachable?}`.
`at` is the rest position of the part pivot in the parent part's local space (rig space when parent is empty).
Poses may carry `painted.<part> {dx, dy, rot, sx, sy, opacity, detach?}`.
Clips may carry the same map on each key. Procedural motion (`painted_motion`) is applied per part and inherited
through the parent chain: breathing and sway on a driver, delayed follow-through on children.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

from . import rigmotion as rm
from .errors import StoryPipeError


def parts_of(rig: dict, view: str) -> dict:
    table = (rig.get("painted_parts") or {}).get(view) or (rig.get("painted_parts") or {}).get("*") or {}
    return table if isinstance(table, dict) else {}


def is_painted(rig: dict, view: str) -> bool:
    return bool(parts_of(rig, view))


def _xf(spec: dict | None) -> dict:
    spec = spec or {}
    return {"dx": float(spec.get("dx", 0)), "dy": float(spec.get("dy", 0)), "rot": float(spec.get("rot", 0)),
            "sx": float(spec.get("sx", 1)), "sy": float(spec.get("sy", 1)),
            "opacity": float(spec.get("opacity", 1)),
            "detach": 1.0 if spec.get("detach") else 0.0}


def _lerp(a: dict, b: dict, w: float) -> dict:
    out = {}
    for k in ("dx", "dy", "rot", "sx", "sy", "opacity", "detach"):
        out[k] = a[k] + (b[k] - a[k]) * w
    return out


def pose_painted(rig: dict, pose_name: str | None, view: str) -> dict:
    spec = rm.pose_spec(rig, pose_name, view) if pose_name else {}
    return {k: _xf(v) for k, v in (spec.get("painted") or {}).items()}


def key_parts(key: dict) -> dict:
    """Part flight map on a clip key. `painted` is the PNG map; `detach` is the same map for SVG parts."""
    out = dict(key.get("painted") or {})
    out.update(key.get("detach") or {})
    return out


def clip_painted(keys: list, t: int, loop: bool = False) -> dict:
    """Interpolate painted transforms across clip keys at t frames after the clip start."""
    from .timeline import key_at
    if not keys:
        return {}
    ki, kt, _wrapped = key_at(keys, t, loop)
    cur = {k: _xf(v) for k, v in key_parts(keys[ki]).items()}
    prev_key = keys[ki - 1] if ki > 0 else keys[ki]
    prev = {k: _xf(v) for k, v in key_parts(prev_key).items()}
    n = int(keys[ki].get("tween", 0) or 0)
    w = 1.0 if n <= 0 else min(1.0, (kt + 1) / (n + 1))
    names = set(prev) | set(cur)
    return {name: _lerp(prev.get(name) or _xf({}), cur.get(name) or _xf({}), w) for name in names}


def _motion(rig: dict, part: str, frame: int, parent_rot_now: float, parent_rot_delayed: float) -> dict:
    spec = ((rig.get("painted_motion") or {}).get(part) or {})
    out = _xf({})
    if spec.get("breathe_px"):
        period = max(1, int(spec.get("breathe_period", 20)))
        out["dy"] += float(spec["breathe_px"]) * math.sin(2 * math.pi * frame / period)
    if spec.get("sway_deg"):
        period = max(1, int(spec.get("sway_period", 36)))
        out["rot"] += float(spec["sway_deg"]) * math.sin(2 * math.pi * frame / period)
    if spec.get("tremble_deg"):
        out["rot"] += float(spec["tremble_deg"]) * math.sin(frame * 2.2)
    if spec.get("follow"):
        gain = float(spec.get("gain", 0.6))
        out["rot"] += gain * (parent_rot_delayed - parent_rot_now)
    return out


def _driver_rot(rig: dict, driver: str, frame: int, posed: dict) -> float:
    base = float((posed.get(driver) or {}).get("rot", 0))
    spec = ((rig.get("painted_motion") or {}).get(driver) or {})
    if spec.get("sway_deg"):
        period = max(1, int(spec.get("sway_period", 36)))
        base += float(spec["sway_deg"]) * math.sin(2 * math.pi * frame / period)
    return base


def resolve(rig: dict, view: str, pose_from: str | None, pose_to: str | None, w: float,
            clip_keys: list | None, clip_t: int, frame: int, swaps: dict | None = None,
            flight: dict | None = None) -> dict:
    """Return {part: {matrix, opacity, art, z, pivot, world_pivot}} in rig space, parents before children."""
    parts = parts_of(rig, view)
    if not parts:
        return {}
    a = pose_painted(rig, pose_from, view)
    b = pose_painted(rig, pose_to or pose_from, view)
    posed = {name: _lerp(a.get(name) or _xf({}), b.get(name) or _xf({}), w) for name in set(a) | set(b) | set(parts)}
    flight = dict(flight or {})
    if not flight and clip_keys:
        flight = clip_painted(clip_keys, clip_t)
    for name, xf in flight.items():
        if xf["detach"] <= 0:
            posed[name] = xf
    # procedural motion, parents first
    order = _draw_order(parts)
    world = {}
    local_rot = {}
    for name in order:
        p = parts[name]
        parent = p.get("parent")
        delay = int(((rig.get("painted_motion") or {}).get(name) or {}).get("delay", 2))
        driver = ((rig.get("painted_motion") or {}).get(name) or {}).get("follow") or parent
        now = _driver_rot(rig, driver, frame, posed) if driver else 0.0
        delayed = _driver_rot(rig, driver, max(0, frame - delay), posed) if driver else 0.0
        mot = _motion(rig, name, frame, now, delayed)
        xf = posed.get(name) or _xf({})
        xf = {**xf, "dx": xf["dx"] + mot["dx"], "dy": xf["dy"] + mot["dy"], "rot": xf["rot"] + mot["rot"]}
        pivot = p.get("pivot") or [0, 0]
        at = p.get("at") or [0, 0]
        fl = flight.get(name) or _xf({})
        detach_w = float(fl.get("detach") or 0.0)
        # Worn local pose stays on the parent chain. Clip dx/dy/rot are flight in rig space after detach.
        local = rm.mul(rm.T(float(at[0]) + xf["dx"], float(at[1]) + xf["dy"]),
                       rm.mul(rm.R(xf["rot"]), rm.mul(rm.S(xf["sx"], xf["sy"]), rm.T(-float(pivot[0]), -float(pivot[1])))))
        if parent:
            if parent not in world:
                raise StoryPipeError("PAINTED_PARENT", f"painted part {name}: parent {parent} missing or cyclic")
            attached = rm.mul(world[parent], local)
        else:
            attached = local
        if detach_w > 0:
            px, py = rm.apply(attached, float(pivot[0]), float(pivot[1]))
            fly = rm.mul(rm.T(fl["dx"] * detach_w, fl["dy"] * detach_w),
                         rm.mul(rm.R(fl["rot"] * detach_w, px, py),
                                rm.S(1.0 + (fl["sx"] - 1.0) * detach_w, 1.0 + (fl["sy"] - 1.0) * detach_w, px, py)))
            mat = rm.mul(fly, attached)
            opacity = xf["opacity"] + (fl["opacity"] - xf["opacity"]) * detach_w
        else:
            mat = attached
            opacity = xf["opacity"]
        world[name] = mat
        local_rot[name] = xf["rot"]
        art = (swaps or {}).get(name) or p.get("art")
        parts[name] = {**p, "_art": art, "_opacity": max(0.0, min(1.0, opacity * float(p.get("opacity", 1)))),
                       "_z": int(p.get("z", 10)), "_mat": mat}
    out = {}
    for name in sorted(parts, key=lambda n: (parts[n].get("_z", 10), n)):
        p = parts[name]
        px, py = rm.apply(p["_mat"], float((p.get("pivot") or [0, 0])[0]), float((p.get("pivot") or [0, 0])[1]))
        out[name] = {"matrix": p["_mat"], "opacity": p["_opacity"], "art": p.get("_art") or p.get("art"),
                     "z": p.get("_z", 10), "pivot_world": [px, py]}
    return out


def _draw_order(parts: dict) -> list[str]:
    seen, order = set(), []

    def walk(name, stack):
        if name in seen:
            return
        if name in stack:
            raise StoryPipeError("PAINTED_PARENT", f"painted part cycle at {name}")
        parent = (parts.get(name) or {}).get("parent")
        if parent:
            if parent not in parts:
                raise StoryPipeError("PAINTED_PARENT", f"painted part {name}: unknown parent {parent}")
            walk(parent, stack | {name})
        seen.add(name)
        order.append(name)

    for name in parts:
        walk(name, set())
    return order


def _svg_parents(root):
    return {c: p for p in root.iter() for c in p}


def _composed_to(el, stop) -> tuple:
    parents = _svg_parents(stop)
    chain = []
    node = el
    while node is not None and node is not stop:
        chain.append(node)
        node = parents.get(node)
    m = rm.I
    for node in reversed(chain):
        m = rm.mul(m, rm.parse_transform(node.get("transform")))
    return m


def _local_pivot(el) -> tuple[float, float]:
    xs, ys = [], []
    for node in el.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "rect":
            x, y = float(node.get("x", 0)), float(node.get("y", 0))
            xs += [x, x + float(node.get("width", 0))]
            ys += [y, y + float(node.get("height", 0))]
        elif tag in ("circle", "ellipse"):
            cx, cy = float(node.get("cx", 0)), float(node.get("cy", 0))
            rx = float(node.get("r", node.get("rx", 0)))
            ry = float(node.get("r", node.get("ry", 0)))
            xs += [cx - rx, cx + rx]
            ys += [cy - ry, cy + ry]
    if not xs:
        return 0.0, 0.0
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def apply_svg_detach(group, prefix: str, flight: dict) -> None:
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
        worn = _composed_to(el, group)
        px, py = _local_pivot(el)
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
