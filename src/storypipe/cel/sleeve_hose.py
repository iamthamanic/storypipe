"""Continuous tapered sleeve hose polygon (issue #17 cleanroom port of variant_b_2d)."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

from ..svgsafe import tag

_LIMB_RE = re.compile(r"^\s*M\s*(-?[\d.]+)[ ,]+(-?[\d.]+)((?:\s*L\s*-?[\d.]+[ ,]+-?[\d.]+)+)\s*$")
_PT_RE = re.compile(r"L\s*(-?[\d.]+)[ ,]+(-?[\d.]+)")


def sleeve_hose_polygon(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    w_sh: float,
    w_wr: float,
    *,
    n_seg: int = 8,
) -> list[tuple[float, float]]:
    """Closed-ish sleeve outline: shoulder p0, elbow p1, wrist p2; taper w_sh → w_wr."""
    c_mid = (
        (p0[0] + p2[0]) * 0.5 + (p1[0] - (p0[0] + p2[0]) * 0.5) * 1.4,
        (p0[1] + p2[1]) * 0.5 + (p1[1] - (p0[1] + p2[1]) * 0.5) * 1.4,
    )
    pts_c: list[tuple[float, float]] = []
    ws_c: list[float] = []
    for s_i in range(n_seg + 1):
        u = s_i / n_seg
        k0, k1, k2 = (1 - u) ** 2, 2 * u * (1 - u), u**2
        pts_c.append(
            (
                k0 * p0[0] + k1 * c_mid[0] + k2 * p2[0],
                k0 * p0[1] + k1 * c_mid[1] + k2 * p2[1],
            )
        )
        ws_c.append(w_sh * (1 - u) + w_wr * u if u > 0.5 else w_sh * (1 - 0.12 * u * 2))
    l_pts, r_pts = [], []
    for idx, (px, py) in enumerate(pts_c):
        pa = pts_c[max(0, idx - 1)]
        pb = pts_c[min(n_seg, idx + 1)]
        tx, ty = pb[0] - pa[0], pb[1] - pa[1]
        ln = math.hypot(tx, ty) or 1.0
        nx, ny = -ty / ln, tx / ln
        l_pts.append((px + nx * ws_c[idx], py + ny * ws_c[idx]))
        r_pts.append((px - nx * ws_c[idx], py - ny * ws_c[idx]))
    dx_out, dy_out = p2[0] - p1[0], p2[1] - p1[1]
    ln_f = math.hypot(dx_out, dy_out) or 1.0
    fx_u, fy_u = dx_out / ln_f, dy_out / ln_f
    return l_pts + [(p2[0] + fx_u * 2.0, p2[1] + fy_u * 2.0)] + r_pts[::-1]


def polygon_area(poly: list[tuple[float, float]]) -> float:
    a = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        a += x1 * y2 - x2 * y1
    return abs(a) * 0.5


def limb_triplet_from_element(el: ET.Element) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]] | None:
    """Shoulder, elbow, wrist from the first 3-point polyline path under a limb group."""
    for p in el.iter(tag("path")):
        m = _LIMB_RE.match(p.get("d", ""))
        if not m:
            continue
        pts = [(float(m.group(1)), float(m.group(2)))] + [
            (float(x), float(y)) for x, y in _PT_RE.findall(m.group(3))
        ]
        if len(pts) >= 3:
            return pts[0], pts[1], pts[2]
    return None


def polygon_to_path_d(poly: list[tuple[float, float]]) -> str:
    if not poly:
        return ""
    pts = " L".join(f"{x:.2f} {y:.2f}" for x, y in poly)
    return f"M{pts} Z"


def _strip_paths(el: ET.Element) -> None:
    for child in list(el):
        if child.tag == tag("path"):
            el.remove(child)
        else:
            _strip_paths(child)


def paint_sleeve_hose_limb(el: ET.Element, cfg: dict) -> bool:
    """Opt-in compose hook: replace stroke limb art with a filled hose polygon."""
    tri = limb_triplet_from_element(el)
    if tri is None:
        return False
    p0, p1, p2 = tri
    w_sh = float(cfg.get("w_sh", 9.0))
    w_wr = float(cfg.get("w_wr", 7.0))
    poly = sleeve_hose_polygon(p0, p1, p2, w_sh, w_wr)
    fill = str(cfg.get("fill", "#556e76"))
    stroke = str(cfg.get("stroke", "#302c32"))
    sw = str(cfg.get("stroke_width", 2.5))
    _strip_paths(el)
    path = ET.SubElement(
        el,
        tag("path"),
        {
            "id": "cel_sleeve_hose",
            "data-cel": "sleeve_hose",
            "d": polygon_to_path_d(poly),
            "fill": fill,
            "stroke": stroke,
            "stroke-width": sw,
            "stroke-linejoin": "round",
            "stroke-linecap": "round",
        },
    )
    return path is not None