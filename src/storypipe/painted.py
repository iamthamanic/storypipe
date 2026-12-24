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


def clip_painted(keys: list, t: int, loop: bool = False) -> dict:
    """Interpolate painted transforms across clip keys at t frames after the clip start."""
    from .timeline import key_at
    if not keys:
        return {}
    ki, kt, _wrapped = key_at(keys, t, loop)
    cur = {k: _xf(v) for k, v in ((keys[ki].get("painted") or {}).items())}
    prev_key = keys[ki - 1] if ki > 0 else keys[ki]
    prev = {k: _xf(v) for k, v in ((prev_key.get("painted") or {}).items())}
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
            clip_keys: list | None, clip_t: int, frame: int, swaps: dict | None = None) -> dict:
    """Return {part: {matrix, opacity, art, z, pivot, world_pivot}} in rig space, parents before children."""
    parts = parts_of(rig, view)
    if not parts:
        return {}
    a = pose_painted(rig, pose_from, view)
    b = pose_painted(rig, pose_to or pose_from, view)
    posed = {name: _lerp(a.get(name) or _xf({}), b.get(name) or _xf({}), w) for name in set(a) | set(b) | set(parts)}
    flight = {}
    if clip_keys:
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
