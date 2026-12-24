"""Speaker-badge captions (E13). Legacy caption drawing stays the default when style is unset."""
from __future__ import annotations

from ..render import _font


def badge_style(project) -> bool:
    return (project.data.get("captions") or {}).get("style") == "speaker_badge"


def speaker_badge(project, role: str) -> dict:
    caps = project.data.get("captions") or {}
    table = caps.get("speakers") or {}
    row = table.get(role) or {}
    return {"label": row.get("label") or role, "color": row.get("color") or "#ffffff",
            "text": row.get("text") or "#101014"}


def layout_badge_caption(cap_state: dict, cap_cfg: dict, layout: dict, scale: float, role: str, project) -> dict:
    from PIL import Image, ImageDraw
    cartoon = next(r for r in layout["regions"].values() if r["kind"] == "cartoon")
    seam = layout.get("seam") or {"y": cartoon["y"] + cartoon["h"], "height": 0}
    size = int(cap_cfg.get("size", 48) * scale)
    font = _font(cap_cfg.get("font"), size, cap_cfg.get("font_variation"))
    badge_font = _font(cap_cfg.get("font"), max(12, int(size * 0.55)), cap_cfg.get("font_variation"))
    d = ImageDraw.Draw(Image.new("L", (4, 4)))
    lines = cap_state["lines"]
    widths = [d.textlength(l, font=font) for l in lines]
    lh = int(size * float(cap_cfg.get("line_height", 1.12)))
    pad_x, pad_y = int(22 * scale), int(10 * scale)
    pill_w = int(max(widths) + 2 * pad_x)
    pill_h = int(lh * len(lines) + 2 * pad_y)
    badge = speaker_badge(project, role)
    bw = int(d.textlength(badge["label"], font=badge_font) + 20 * scale)
    bh = int(badge_font.size + 10 * scale)
    gap = int(6 * scale)
    cx = layout["width"] / 2
    pill_x0 = int(cx - pill_w / 2)
    pill_y1 = int(seam["y"] - 8 * scale)
    pill_y0 = pill_y1 - pill_h
    badge_x0 = int(cx - bw / 2)
    badge_y1 = pill_y0 - gap
    badge_y0 = badge_y1 - bh
    ops = []
    y = pill_y0 + pad_y
    for line, w in zip(lines, widths):
        ops.append({"xy": (cx - w / 2, y), "text": line, "fill": cap_cfg.get("color", "#fff8e6")})
        y += lh
    return {
        "style": "speaker_badge",
        "ops": ops,
        "font": [cap_cfg.get("font"), size, cap_cfg.get("font_variation")],
        "badge_font": [cap_cfg.get("font"), badge_font.size, cap_cfg.get("font_variation")],
        "stroke": 0,
        "stroke_fill": cap_cfg.get("stroke", "#302c32"),
        "pill": {"box": [pill_x0, pill_y0, pill_x0 + pill_w, pill_y1],
                 "fill": cap_cfg.get("pill_fill", "#1a1a1e"),
                 "border": cap_cfg.get("pill_border", seam.get("color") or "#E6B84C"),
                 "radius": int(18 * scale), "border_width": max(2, int(3 * scale))},
        "badge": {"box": [badge_x0, badge_y0, badge_x0 + bw, badge_y1],
                  "fill": badge["color"], "text": badge["label"], "text_fill": badge["text"],
                  "radius": int(10 * scale)},
        "bbox": [pill_x0, badge_y0, pill_x0 + pill_w, pill_y1],
        "size": size,
    }


def draw_badge_caption(img, cap: dict):
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    pill, badge = cap["pill"], cap["badge"]
    d.rounded_rectangle(pill["box"], radius=pill["radius"], fill=pill["fill"],
                        outline=pill["border"], width=pill["border_width"])
    d.rounded_rectangle(badge["box"], radius=badge["radius"], fill=badge["fill"])
    bf = _font(*cap["badge_font"])
    tw = d.textlength(badge["text"], font=bf)
    bx0, by0, bx1, by1 = badge["box"]
    d.text(((bx0 + bx1) / 2 - tw / 2, by0 + (by1 - by0 - bf.size) / 2 - 1),
           badge["text"], font=bf, fill=badge["text_fill"])
    f = _font(*cap["font"])
    for op in cap["ops"]:
        d.text(op["xy"], op["text"], font=f, fill=op["fill"])
    return img
