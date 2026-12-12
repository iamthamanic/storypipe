"""Object-centric grasp geometry for the procedural PoC.

Medicine bottle first: cylinder + cap from the existing SVG viewBox / grip metadata
(``props.medicine_bottle.views.front.grips.wrap_M``: diameter_px, at, type=wrap).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class CylinderObject:
    """Axis-aligned bottle approx in model space (metres-ish, matching hand units)."""
    name: str
    center: tuple[float, float, float]  # body centre
    radius: float
    height: float  # body height along +Y
    cap_radius: float
    cap_height: float
    mass: float = 0.08  # kg, relative for scoring only

    @property
    def axis_y0(self) -> float:
        return self.center[1] - self.height * 0.5

    @property
    def axis_y1(self) -> float:
        return self.center[1] + self.height * 0.5

    def point_inside(self, p: tuple[float, float, float], margin: float = 0.0) -> bool:
        x, y, z = p
        dx, dz = x - self.center[0], z - self.center[2]
        if self.axis_y0 - margin <= y <= self.axis_y1 + margin:
            return dx * dx + dz * dz <= (self.radius + margin) ** 2
        # cap
        if self.axis_y1 - margin <= y <= self.axis_y1 + self.cap_height + margin:
            return dx * dx + dz * dz <= (self.cap_radius + margin) ** 2
        return False

    def capsule_penetration(self, a: tuple[float, float, float], b: tuple[float, float, float],
                            rad: float, samples: int = 6) -> float:
        """Max radial penetration of a capsule into the body cylinder (0 = clear)."""
        worst = 0.0
        for i in range(samples + 1):
            t = i / samples
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
            y = p[1]
            if not (self.axis_y0 - rad <= y <= self.axis_y1 + self.cap_height + rad):
                continue
            r_obj = self.radius if y <= self.axis_y1 else self.cap_radius
            dist = math.hypot(p[0] - self.center[0], p[2] - self.center[2])
            pen = (r_obj + rad) - dist
            if pen > worst:
                worst = pen
        return worst

    def surface_normal_at(self, p: tuple[float, float, float]) -> tuple[float, float, float]:
        dx, dz = p[0] - self.center[0], p[2] - self.center[2]
        n = math.hypot(dx, dz) or 1.0
        return (dx / n, 0.0, dz / n)


def medicine_bottle_from_svg(*, diameter_px=23.0, art_to_model: float = 0.001) -> CylinderObject:
    """Map starter ``medicine_bottle.svg`` + ``wrap_M`` grip into model space.

    SVG: viewBox 0..120 × 0..160, body ~x25..95, grip at (60,80), diameter_px≈23.
    Model: Y up, bottle standing at origin.
    """
    s = art_to_model
    r = diameter_px * 0.5 * s
    return CylinderObject(
        name="medicine_bottle",
        center=(0.0, 0.0, 0.0),
        radius=r,
        height=88.0 * s,
        cap_radius=r * 0.85,
        cap_height=27.0 * s,
        mass=0.08,
    )


# Precomputed Katulu bottle at unit scale matching HandProportions (~palm width 0.072)
KATULU_MEDICINE_BOTTLE = CylinderObject(
    name="medicine_bottle",
    center=(0.0, 0.0, 0.0),
    radius=0.023,       # ~ half of diameter_px 23 at 0.002 m/px → use 23mm feel in art units
    height=0.088,
    cap_radius=0.0195,
    cap_height=0.027,
    mass=0.08,
)


def bottle_svg_snippet() -> str:
    """Inline the public starter bottle paths (Katulu stroke) for PoC compositing."""
    return (
        '<g id="medicine_bottle">'
        '<rect x="-29" y="52" width="58" height="27" rx="4" fill="#ede5d7" stroke="#302c32" stroke-width="3"/>'
        '<path d="M-25 37 L-35 23 V-65 Q-35 -73 -25 -73 H25 Q35 -73 35 -65 V23 L25 37 Z" '
        'fill="#c98e4d" stroke="#302c32" stroke-width="3" stroke-linejoin="round"/>'
        '<rect x="-34" y="-11" width="68" height="51" rx="2" fill="#f3eddf" stroke="#302c32" stroke-width="3"/>'
        '<path d="M0 -3 V22 M-12 9 H12" fill="none" stroke="#ab4545" stroke-width="7" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M-20 30 H20" fill="none" stroke="#77776c" stroke-width="2"/>'
        "</g>"
    )
