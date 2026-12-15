"""Object-centric grasp geometry for the procedural PoC.

Medicine bottle first: cylinder + cap from the existing SVG viewBox / grip metadata
(``props.medicine_bottle.views.front.grips.wrap_M``: diameter_px, at, type=wrap).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path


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
    # Provenance / art for visual review
    diameter_px: float = 23.0
    viewBox: tuple[float, float, float, float] = (0.0, 0.0, 120.0, 160.0)
    grip_at_px: tuple[float, float] = (60.0, 80.0)
    svg_path: str | None = None
    svg_inner: str | None = None
    source: dict = field(default_factory=dict)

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
        """Signed radial overlap of a capsule vs the body/cap cylinder.

        Positive = penetration into the solid; negative = clearance; 0 = exact
        surface contact. Returns the **maximum** signed value over samples (worst
        penetration). Segments that never overlap the cylinder's Y range return a
        large negative clearance (not 0 — 0 would falsely look like contact).
        """
        worst = None
        for i in range(samples + 1):
            t = i / samples
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
            y = p[1]
            if not (self.axis_y0 - rad <= y <= self.axis_y1 + self.cap_height + rad):
                continue
            r_obj = self.radius if y <= self.axis_y1 else self.cap_radius
            dist = math.hypot(p[0] - self.center[0], p[2] - self.center[2])
            pen = (r_obj + rad) - dist
            if worst is None or pen > worst:
                worst = pen
        return float(worst) if worst is not None else -1.0

    def surface_normal_at(self, p: tuple[float, float, float]) -> tuple[float, float, float]:
        dx, dz = p[0] - self.center[0], p[2] - self.center[2]
        n = math.hypot(dx, dz) or 1.0
        return (dx / n, 0.0, dz / n)


# Series paths (private). PoC reads when present; otherwise falls back to bundled paths.
_DEFAULT_SERIES_BOTTLE = (
    Path.home()
    / "storypipe-private/katulu-series-rig2/library/starter/props/medicine_bottle.svg"
)
_DEFAULT_SERIES_COMMIT = "9f6ae4bbaf98b0e511a2560b8264b824635bd39e"

# Bundled path content (same vectors as series starter) for offline / CI.
_BUNDLED_BOTTLE_INNER = (
    '<rect x="31" y="12" width="58" height="27" rx="4" fill="#ede5d7" stroke="#302c32" stroke-width="3"/>'
    '<path d="M35 37 L25 51 V139 Q25 147 35 147 H85 Q95 147 95 139 V51 L85 37 Z" '
    'fill="#c98e4d" stroke="#302c32" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>'
    '<rect x="26" y="69" width="68" height="51" rx="2" fill="#f3eddf" stroke="#302c32" stroke-width="3"/>'
    '<path d="M60 77 V102 M48 89 H72" fill="none" stroke="#ab4545" stroke-width="7" '
    'stroke-linejoin="round" stroke-linecap="round"/>'
    '<path d="M40 110 H80" fill="none" stroke="#77776c" stroke-width="2" '
    'stroke-linejoin="round" stroke-linecap="round"/>'
    '<path d="M41 16 V34 M51 16 V34 M61 16 V34 M71 16 V34 M81 16 V34" fill="none" '
    'stroke="#aaa397" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>'
)


def _svg_inner_from_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    m = re.search(r"<svg[^>]*>(.*)</svg>\s*$", text, flags=re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else None


def medicine_bottle_from_svg(
    *,
    diameter_px: float = 23.0,
    art_to_model: float | None = None,
    diameter_m: float = 0.046,
    svg_path: Path | None = None,
    series_commit: str = _DEFAULT_SERIES_COMMIT,
) -> CylinderObject:
    """Map series ``medicine_bottle.svg`` + ``wrap_M`` grip into shared-world metres.

    SVG: viewBox 0..120 × 0..160, grip at (60,80), diameter_px=23 (manifest).
    Body art spans ~y37..147 (height 110), cap ~y12..39 (height 27).
    Model: Y up, bottle standing with body centre at origin.
    """
    # Prefer mapping diameter_px → diameter_m so hand/bottle share one scale.
    s = float(art_to_model) if art_to_model is not None else (diameter_m / float(diameter_px))
    r = diameter_px * 0.5 * s
    path = Path(svg_path) if svg_path else _DEFAULT_SERIES_BOTTLE
    inner = _svg_inner_from_file(path) or _BUNDLED_BOTTLE_INNER
    # Cap in 2D art is a wide rect; cylindrical 3D uses a screw-cap ≈ body radius
    # so the Three.js / grasp silhouette matches Katulu (not a mushroom).
    return CylinderObject(
        name="medicine_bottle",
        center=(0.0, 0.0, 0.0),
        radius=r,
        height=110.0 * s,  # body path y37→147
        cap_radius=r * 1.12,
        cap_height=27.0 * s,
        mass=0.08,
        diameter_px=float(diameter_px),
        viewBox=(0.0, 0.0, 120.0, 160.0),
        grip_at_px=(60.0, 80.0),
        svg_path=str(path) if path.is_file() else None,
        svg_inner=inner,
        source={
            "kind": "katulu_series_medicine_bottle",
            "series_git_commit": series_commit,
            "manifest_grip": "props.medicine_bottle.views.front.grips.wrap_M",
            "diameter_px": diameter_px,
            "diameter_m": 2.0 * r,
            "art_to_model": s,
            "svg": str(path),
            "svg_loaded_from_disk": path.is_file(),
        },
    )


# Precomputed Katulu bottle matching HandProportions.katulu_rig2() diameter_m=0.046
KATULU_MEDICINE_BOTTLE = medicine_bottle_from_svg(diameter_px=23.0, diameter_m=0.046)


def bottle_svg_snippet() -> str:
    """Inline series (or bundled) bottle paths for PoC compositing — art-space coords."""
    inner = KATULU_MEDICINE_BOTTLE.svg_inner or _BUNDLED_BOTTLE_INNER
    return f'<g id="medicine_bottle">{inner}</g>'
