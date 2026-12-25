"""Region camera (E6): crop, pan, push-in, zoom and Dutch rotation from a larger cartoon canvas."""
from __future__ import annotations

import math

from ..rigmotion import ease


def _cam(spec: dict | None, canvas: tuple[int, int]) -> dict:
    spec = spec or {}
    cw, ch = canvas
    return {"zoom": float(spec.get("zoom", 1.0)),
            "cx": float(spec.get("cx", cw / 2)),
            "cy": float(spec.get("cy", ch / 2)),
            "rot": float(spec.get("rot", 0.0))}


def lerp_camera(region_camera: dict | None, t: float, canvas: tuple[int, int]) -> dict | None:
    if not region_camera:
        return None
    a = _cam(region_camera.get("from") or region_camera, canvas)
    b = _cam(region_camera.get("to") or region_camera.get("from") or region_camera, canvas)
    curve = region_camera.get("curve") or "ease_in_out"
    k = ease(max(0.0, min(1.0, t)), curve) if region_camera.get("to") else 1.0
    if not region_camera.get("to"):
        return a
    return {key: a[key] + (b[key] - a[key]) * k for key in a}


def apply_region_camera(img, cam: dict | None, out_w: int, out_h: int):
    """Sample a zoom/pan/rotate window from img and scale it to out_w x out_h. Rotation is scaled up so corners stay covered."""
    from PIL import Image
    if not cam:
        if img.size != (out_w, out_h):
            return img.resize((out_w, out_h), Image.Resampling.BICUBIC)
        return img
    zoom = max(0.2, float(cam.get("zoom", 1.0)))
    rot = float(cam.get("rot", 0.0))
    cx, cy = float(cam["cx"]), float(cam["cy"])
    # cover the output after rotation: enlarge the source window
    if rot:
        r = abs(math.radians(rot))
        cover = math.cos(r) + max(out_w / out_h, out_h / out_w) * math.sin(r)
    else:
        cover = 1.0
    win_w = out_w / zoom
    win_h = out_h / zoom
    # work in canvas pixels: img is the canvas
    src_w = win_w * (img.width / out_w) * cover
    src_h = win_h * (img.height / out_h) * cover
    # map cx,cy from authored canvas coords if they look like canvas space; otherwise treat as image px
    if cx <= img.width * 1.5:
        px, py = cx * (img.width / max(img.width, 1)), cy * (img.height / max(img.height, 1))
        # if cx was authored against a larger canvas equal to img size, use directly
        px, py = cx, cy
    else:
        px, py = img.width / 2, img.height / 2
    if rot:
        img = img.rotate(-rot, resample=Image.Resampling.BICUBIC, center=(px, py), expand=False)
    x0 = int(round(px - src_w / 2))
    y0 = int(round(py - src_h / 2))
    x1 = int(round(px + src_w / 2))
    y1 = int(round(py + src_h / 2))
    # clamp by shifting, never invent black if the canvas is large enough
    if x0 < 0:
        x1 -= x0
        x0 = 0
    if y0 < 0:
        y1 -= y0
        y0 = 0
    if x1 > img.width:
        x0 -= x1 - img.width
        x1 = img.width
    if y1 > img.height:
        y0 -= y1 - img.height
        y1 = img.height
    x0, y0 = max(0, x0), max(0, y0)
    crop = img.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)))
    return crop.resize((out_w, out_h), Image.Resampling.BICUBIC)


def canvas_size(layout: dict, region_camera: dict | None, region: dict) -> tuple[int, int]:
    if region_camera and region_camera.get("canvas"):
        c = region_camera["canvas"]
        return int(c[0]), int(c[1])
    raw = None
    for r in layout.get("regions", {}).values():
        if r.get("kind") == "cartoon" and r.get("canvas"):
            raw = r["canvas"]
    if raw:
        return int(raw[0]), int(raw[1])
    return int(region["w"]), int(region["h"])
