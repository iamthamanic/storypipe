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
import re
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
            flight: dict | None = None, frozen: dict | None = None) -> dict:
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
        if detach_w > 0 and frozen and name in frozen:
            attached = frozen[name]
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


def _nums(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text or "")]


def _cubic(p0, p1, p2, p3, n=12):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]))
    return out


def _quad(p0, p1, p2, n=10):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u**2 * p0[0] + 2 * u * t * p1[0] + t**2 * p2[0],
                    u**2 * p0[1] + 2 * u * t * p1[1] + t**2 * p2[1]))
    return out


def _arc(x1, y1, rx, ry, phi, large, sweep, x2, y2, n=16):
    """Sample an SVG elliptical arc. Degenerate radii fall back to the endpoints."""
    if rx == 0 or ry == 0:
        return [(x1, y1), (x2, y2)]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi % 360)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p = cos_p * dx + sin_p * dy
    y1p = -sin_p * dx + cos_p * dy
    lam = (x1p / rx) ** 2 + (y1p / ry) ** 2
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx**2 * ry**2 - rx**2 * y1p**2 - ry**2 * x1p**2
    den = rx**2 * y1p**2 + ry**2 * x1p**2
    coef = 0.0 if den == 0 else math.sqrt(max(0.0, num / den))
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, coef * -ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (x1 + x2) / 2
    cy = sin_p * cxp + cos_p * cyp + (y1 + y2) / 2

    def angle(ux, uy, vx, vy):
        dot = ux * vx + uy * vy
        nrm = math.hypot(ux, uy) * math.hypot(vx, vy)
        ang = math.acos(max(-1.0, min(1.0, dot / nrm))) if nrm else 0.0
        return -ang if ux * vy - uy * vx < 0 else ang

    theta = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    delta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and delta > 0:
        delta -= 2 * math.pi
    elif sweep and delta < 0:
        delta += 2 * math.pi
    out = []
    for i in range(n + 1):
        t = theta + delta * i / n
        x = cos_p * rx * math.cos(t) - sin_p * ry * math.sin(t) + cx
        y = sin_p * rx * math.cos(t) + cos_p * ry * math.sin(t) + cy
        out.append((x, y))
    return out


def path_samples(d: str) -> list[tuple[float, float]]:
    """Points along an SVG path, including curves, arcs, and relative commands."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d or "")
    arity = {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}
    pts, i, cmd = [], 0, None
    cx = cy = sx = sy = 0.0
    prev_c = prev_q = None
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                pts.append((sx, sy))
                cx, cy = sx, sy
                prev_c = prev_q = None
                continue
        if cmd is None:
            break
        U, rel = cmd.upper(), cmd.islower()
        n = arity[U]
        try:
            v = [float(x) for x in toks[i:i + n]]
        except ValueError:
            break
        if len(v) < n:
            break
        i += n
        ox, oy = (cx, cy) if rel else (0.0, 0.0)
        if U == "H":
            cx = cx + v[0] if rel else v[0]
            pts.append((cx, cy))
        elif U == "V":
            cy = cy + v[0] if rel else v[0]
            pts.append((cx, cy))
        elif U == "A":
            x2, y2 = (cx + v[5], cy + v[6]) if rel else (v[5], v[6])
            pts.extend(_arc(cx, cy, v[0], v[1], v[2], v[3], v[4], x2, y2))
            cx, cy = x2, y2
        elif U == "C":
            p1 = (v[0] + ox, v[1] + oy)
            p2 = (v[2] + ox, v[3] + oy)
            p3 = (v[4] + ox, v[5] + oy)
            pts.extend(_cubic((cx, cy), p1, p2, p3))
            prev_c, prev_q = p2, None
            cx, cy = p3
        elif U == "S":
            p1 = (2 * cx - prev_c[0], 2 * cy - prev_c[1]) if prev_c else (cx, cy)
            p2 = (v[0] + ox, v[1] + oy)
            p3 = (v[2] + ox, v[3] + oy)
            pts.extend(_cubic((cx, cy), p1, p2, p3))
            prev_c, prev_q = p2, None
            cx, cy = p3
        elif U == "Q":
            p1 = (v[0] + ox, v[1] + oy)
            p2 = (v[2] + ox, v[3] + oy)
            pts.extend(_quad((cx, cy), p1, p2))
            prev_q, prev_c = p1, None
            cx, cy = p2
        elif U == "T":
            p1 = (2 * cx - prev_q[0], 2 * cy - prev_q[1]) if prev_q else (cx, cy)
            p2 = (v[0] + ox, v[1] + oy)
            pts.extend(_quad((cx, cy), p1, p2))
            prev_q, prev_c = p1, None
            cx, cy = p2
        else:
            cx, cy = v[0] + ox, v[1] + oy
            pts.append((cx, cy))
            if U == "M":
                sx, sy = cx, cy
                cmd = "l" if rel else "L"
            prev_c = prev_q = None
        if U not in ("C", "S", "Q", "T"):
            prev_c = prev_q = None
    return pts


def _shape_points(node) -> list[tuple[float, float]]:
    tag = node.tag.rsplit("}", 1)[-1]
    if tag == "rect":
        x, y = float(node.get("x", 0)), float(node.get("y", 0))
        w, h = float(node.get("width", 0)), float(node.get("height", 0))
        return [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
    if tag in ("circle", "ellipse"):
        cx, cy = float(node.get("cx", 0)), float(node.get("cy", 0))
        rx = float(node.get("r", node.get("rx", 0)))
        ry = float(node.get("r", node.get("ry", 0)))
        return [(cx - rx, cy - ry), (cx + rx, cy - ry), (cx - rx, cy + ry), (cx + rx, cy + ry)]
    if tag == "line":
        return [(float(node.get("x1", 0)), float(node.get("y1", 0))),
                (float(node.get("x2", 0)), float(node.get("y2", 0)))]
    if tag in ("polygon", "polyline"):
        n = _nums(node.get("points", ""))
        return list(zip(n[0::2], n[1::2]))
    if tag == "path":
        return path_samples(node.get("d", ""))
    return []


def geometry_bbox(el) -> tuple[float, float, float, float] | None:
    """Axis-aligned bounds of drawable geometry in el's child space, including nested transforms and <use>."""
    ids = {n.get("id"): n for n in el.iter() if n.get("id")}
    xs, ys = [], []

    def walk(node, m, stack):
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "use":
            href = node.get("href") or node.get("{http://www.w3.org/1999/xlink}href") or ""
            target = ids.get(href[1:]) if href.startswith("#") else None
            if target is None or id(target) in stack:
                return
            um = rm.mul(m, rm.T(float(node.get("x", 0)), float(node.get("y", 0))))
            um = rm.mul(um, rm.parse_transform(node.get("transform")))
            walk(target, um, stack | {id(target)})
            return
        here = m if node is el else rm.mul(m, rm.parse_transform(node.get("transform")))
        for x, y in _shape_points(node):
            px, py = rm.apply(here, x, y)
            xs.append(px)
            ys.append(py)
        if tag == "use":
            return
        for child in node:
            walk(child, here, stack)

    walk(el, rm.I, set())
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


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
