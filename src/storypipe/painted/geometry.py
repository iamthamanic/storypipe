"""SVG path sampling, shape points, and geometry bbox."""
from __future__ import annotations

import math
import re
from .. import rigmotion as rm
from ..errors import StoryPipeError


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
