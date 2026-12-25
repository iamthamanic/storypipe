"""Composite one split-screen output frame: cartoon region, live region, seam, optional crossfade."""
from __future__ import annotations

import io

from .captions import draw_badge_caption
from .layout import parse_color, region_of
from .video import live_image


def blend(a, b, t: float):
    from PIL import Image
    t = max(0.0, min(1.0, t))
    return Image.blend(a, b, t)


def cartoon_raster(svg: bytes, w: int, h: int):
    import cairosvg
    from PIL import Image
    png = cairosvg.svg2png(bytestring=svg, output_width=w, output_height=h)
    return Image.open(io.BytesIO(png)).convert("RGBA")


def paste_regions(canvas, cartoon, live, layout: dict):
    from PIL import ImageDraw
    top, bot = region_of(layout, "cartoon"), region_of(layout, "source_video")
    if cartoon.size != (top["w"], top["h"]):
        cartoon = cartoon.resize((top["w"], top["h"]))
    if live.size != (bot["w"], bot["h"]):
        live = live.resize((bot["w"], bot["h"]))
    canvas.paste(cartoon, (top["x"], top["y"]))
    canvas.paste(live, (bot["x"], bot["y"]))
    seam = layout.get("seam")
    if seam:
        rgb = parse_color(seam["color"])
        y0 = seam["y"]
        ImageDraw.Draw(canvas).rectangle([0, y0, layout["width"] - 1, y0 + seam["height"] - 1], fill=rgb)
    return canvas


def render_split_frame(job: dict) -> None:
    """job keys: out, svg, cap, layout, live (frames, block, t, fps), prev (optional crossfade)."""
    from PIL import Image
    layout = job["layout"]
    canvas = Image.new("RGB", (layout["width"], layout["height"]), (0, 0, 0))
    top = region_of(layout, "cartoon")
    bot = region_of(layout, "source_video")
    cw, ch = job.get("canvas") or (top["w"], top["h"])
    cartoon = cartoon_raster(job["svg"], cw, ch) if job.get("svg") else Image.new("RGBA", (cw, ch), (0, 0, 0, 255))
    if job.get("overlays"):
        cartoon = cartoon.convert("RGBA")
        for ov in job["overlays"]:
            cartoon = __import__("storypipe.splitscreen.fx", fromlist=["paste_overlay"]).paste_overlay(
                cartoon, ov["image"], ov["xy"], ov.get("scale", 1.0))
    cartoon = cartoon.convert("RGB")
    if job.get("shimmer") is not None:
        from .fx import apply_shimmer
        cartoon = apply_shimmer(cartoon, float(job["shimmer"]))
    from .camera import apply_region_camera
    cartoon = apply_region_camera(cartoon, job.get("region_cam"), top["w"], top["h"])
    live, src_idx, crop = live_image(job["frames"], job["block"], job["t_in_block"], job["fps"], bot["w"], bot["h"])
    paste_regions(canvas, cartoon, live, layout)
    prev = job.get("prev")
    fade = float(job.get("fade") or 0)
    cartoon_fade = float(job.get("cartoon_fade") or 0)
    if prev and fade > 0:
        older = Image.new("RGB", canvas.size, (0, 0, 0))
        pc = cartoon_raster(prev["svg"], cw, ch) if prev.get("svg") else Image.new("RGBA", (cw, ch), (0, 0, 0, 255))
        pc = apply_region_camera(pc.convert("RGB"), prev.get("region_cam"), top["w"], top["h"])
        pl, _, _ = live_image(job["frames"], prev["block"], prev["t_in_block"], job["fps"], bot["w"], bot["h"])
        paste_regions(older, pc, pl, layout)
        canvas = blend(older, canvas, fade)
    elif job.get("prev_cartoon_svg") and cartoon_fade > 0:
        older_c = cartoon_raster(job["prev_cartoon_svg"], cw, ch).convert("RGB")
        older_c = apply_region_camera(older_c, job.get("prev_region_cam"), top["w"], top["h"])
        mixed = blend(older_c, cartoon, cartoon_fade)
        canvas.paste(mixed, (top["x"], top["y"]))
    if job.get("cap"):
        if job["cap"].get("style") == "speaker_badge":
            canvas = draw_badge_caption(canvas, job["cap"])
        else:
            from ..render import draw_plate, _font
            from PIL import ImageDraw
            canvas = draw_plate(canvas, job["cap"].get("plate"))
            d = ImageDraw.Draw(canvas)
            f = _font(*job["cap"]["font"])
            for op in job["cap"]["ops"]:
                d.text(op["xy"], op["text"], font=f, fill=op["fill"],
                       stroke_width=job["cap"]["stroke"], stroke_fill=job["cap"]["stroke_fill"])
    Path = __import__("pathlib").Path
    out = Path(job["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    import os
    tmp = Path(f"{out}.tmp{os.getpid()}.png")
    canvas.save(tmp, compress_level=3)
    tmp.replace(out)
    job["_src_frame"] = src_idx
    job["_crop"] = crop
