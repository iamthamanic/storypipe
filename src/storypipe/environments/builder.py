"""Rule-based Modular Scene Builder (no paid LLM required).

Assembles SVG backdrop layers from taxonomy + style + furniture slots. Output feeds the
existing library backgrounds path used by compose.py.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..errors import StoryPipeError
from ..util import check_id, sha_bytes, utc_now
from .semantics import default_room_semantics
from .style import get_style
from .taxonomy import TAXONOMY, validate_taxonomy


def _svg(body: str, w: int = 1080, h: int = 1920) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">{body}</svg>'


def build_backdrop_layers(
    *,
    template_id: str,
    taxonomy: str,
    subtype: str,
    style_id: str = "katulu_toon",
    furniture: list[dict] | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """Return {back_svg, foreground_svg, semantics, style, meta} for a modular room."""
    validate_taxonomy(taxonomy, subtype)
    style = get_style(style_id)
    fills = style["fills"]
    stroke = style["stroke"]
    sw = style["stroke_width_main"]
    check_id(template_id, "template_id")

    # Vertical composition: ceiling band, walls with perspective guides, floor band, modular furniture rects.
    ceiling, wall, panel_a, panel_b, floor, accent = fills[1], fills[0], fills[2], fills[3], fills[4], fills[5]
    furniture = furniture or _default_furniture(subtype)
    parts_back = [
        f'<rect x="0" y="0" width="1080" height="1920" fill="{wall}"/>',
        f'<rect x="0" y="0" width="1080" height="260" fill="{ceiling}"/>',
        f'<path d="M0 400 L1080 325 M0 900 L1080 810 M0 1440 L1080 1320" fill="none" stroke="{panel_b}" stroke-width="{style["stroke_width_guide"]}" stroke-linejoin="round"/>',
        f'<rect x="0" y="1390" width="1080" height="530" fill="{floor}"/>',
    ]
    for i, f in enumerate(furniture):
        x, y, w, h = f["rect"]
        fill = f.get("fill", panel_a if i % 2 == 0 else panel_b)
        rx = f.get("rx", style.get("corner_radius", 8))
        parts_back.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        )
        if f.get("accent"):
            ax, ay, aw, ah = f["accent"]
            parts_back.append(
                f'<rect x="{ax}" y="{ay}" width="{aw}" height="{ah}" rx="4" fill="{accent}" stroke="{stroke}" stroke-width="4"/>'
            )
    if title:
        safe = title.replace("&", "&amp;").replace("<", "&lt;")
        parts_back.append(
            f'<text x="540" y="180" text-anchor="middle" font-family="system-ui,sans-serif" font-size="36" fill="{stroke}" opacity="0.35">{safe}</text>'
        )

    # Foreground: floor lip / counter edge for actor occlusion (matches existing bg foreground usage).
    fg = [
        f'<rect x="0" y="1800" width="1080" height="120" fill="{floor}" stroke="{stroke}" stroke-width="4"/>',
        f'<rect x="80" y="1680" width="920" height="40" rx="6" fill="{panel_b}" stroke="{stroke}" stroke-width="4" opacity="0.85"/>',
    ]
    back_svg = _svg("".join(parts_back))
    fg_svg = _svg("".join(fg))
    semantics = default_room_semantics()
    return {
        "template_id": template_id,
        "taxonomy": taxonomy,
        "subtype": subtype,
        "style_id": style_id,
        "style": style,
        "back_svg": back_svg,
        "foreground_svg": fg_svg,
        "semantics": semantics,
        "furniture": furniture,
        "built_utc": utc_now(),
        "builder": "storypipe.environments.builder/1",
        "visual_status": style.get("status"),
    }


def _default_furniture(subtype: str) -> list[dict]:
    # Rule table — not generative.
    tables = {
        "lab": [
            {"id": "bench_l", "rect": [55, 540, 370, 350], "accent": [90, 590, 120, 80]},
            {"id": "cabinet_r", "rect": [540, 480, 460, 370], "accent": [655, 560, 160, 120]},
        ],
        "office": [
            {"id": "desk", "rect": [120, 700, 840, 280], "accent": [200, 740, 200, 120]},
            {"id": "shelf", "rect": [80, 420, 280, 240]},
        ],
        "home": [
            {"id": "sofa", "rect": [140, 820, 620, 260]},
            {"id": "window", "rect": [780, 420, 220, 320], "accent": [800, 450, 180, 260]},
        ],
        "restaurant": [
            {"id": "table", "rect": [280, 780, 520, 220], "accent": [360, 820, 360, 80]},
            {"id": "booth", "rect": [80, 600, 200, 400]},
        ],
        "studio": [
            {"id": "desk", "rect": [160, 760, 760, 240]},
            {"id": "screen", "rect": [300, 420, 480, 280], "accent": [330, 450, 420, 220]},
        ],
        "street": [
            {"id": "building_l", "rect": [40, 360, 360, 980]},
            {"id": "building_r", "rect": [680, 300, 360, 1040]},
        ],
    }
    return tables.get(subtype, tables["office"])


def write_template_svgs(built: dict, out_dir: Path) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    back = out_dir / "back.svg"
    fg = out_dir / "foreground.svg"
    back.write_text(built["back_svg"], encoding="utf-8")
    fg.write_text(built["foreground_svg"], encoding="utf-8")
    return {
        "back": str(back),
        "foreground": str(fg),
        "back_sha256": sha_bytes(built["back_svg"].encode()),
        "foreground_sha256": sha_bytes(built["foreground_svg"].encode()),
    }


def list_builder_subtypes(taxonomy: str | None = None) -> dict:
    if taxonomy:
        if taxonomy not in TAXONOMY:
            raise StoryPipeError("ENV_TAXONOMY", f"unknown {taxonomy}")
        return {taxonomy: TAXONOMY[taxonomy]["subtypes"]}
    return {k: v["subtypes"] for k, v in TAXONOMY.items()}
