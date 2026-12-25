"""Anchored overlays (E11), masked shimmer (E11), and rhythm display pulses (E12)."""
from __future__ import annotations


def actor_anchor(shot: dict, state: dict, actor_id: str, anchor: str, W: int, H: int, library) -> tuple[float, float] | None:
    a = next((x for x in shot.get("actors", []) if x["instance_id"] == actor_id), None)
    if not a:
        return None
    rig = library.rig(a["rig"])
    painted = ((state or {}).get("painted") or {}).get(actor_id)
    if painted:
        from ..painted import anchor_rig
        hit = anchor_rig(painted, rig, a["angle"], anchor)
        if hit:
            from ..compose import actor_matrix
            s, tx, ty = actor_matrix(a, rig, W, H)
            return tx + hit[0] * s, ty + hit[1] * s
    anchors = rig.get("anchors") or {}
    if anchor in anchors:
        at = (anchors[anchor].get("at") or {}).get(a["angle"]) or anchors[anchor].get("at")
        if isinstance(at, (list, tuple)) and len(at) >= 2:
            from ..compose import actor_matrix
            s, tx, ty = actor_matrix(a, rig, W, H)
            return tx + float(at[0]) * s, ty + float(at[1]) * s
    # defaults in rig px
    defaults = {"hip": [150, 280], "head": [150, 110], "ground": list(rig.get("ground") or [150, 434]),
                "neck": [150, 200]}
    pt = defaults.get(anchor) or defaults["hip"]
    from ..compose import actor_matrix
    s, tx, ty = actor_matrix(a, rig, W, H)
    return tx + pt[0] * s, ty + pt[1] * s


def paste_overlay(canvas, overlay_img, xy, scale=1.0):
    from PIL import Image
    im = overlay_img.convert("RGBA")
    if scale != 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.Resampling.NEAREST)
    x = int(round(xy[0] - im.width / 2))
    y = int(round(xy[1] - im.height / 2))
    canvas.paste(im, (x, y), im)
    return canvas


def apply_shimmer(cartoon, t: float, color=(255, 248, 200), strength=0.45, direction="diag"):
    """Soft light streak that travels once across the cartoon, masked to non-background-ish pixels via luminance edges.
    A dedicated mask image can be supplied by the caller; here the cartoon's own darker figure is the silhouette."""
    import numpy as np
    from PIL import Image
    arr = np.asarray(cartoon.convert("RGB"), dtype=np.float32)
    # silhouette: pixels that differ from the corner background
    bg = arr[2, 2]
    dist = np.linalg.norm(arr - bg, axis=2)
    mask = (dist > 18).astype(np.float32)
    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w]
    if direction == "diag":
        coord = (xx / max(1, w) + yy / max(1, h)) / 2.0
    elif direction == "v":
        coord = yy / max(1, h)
    else:
        coord = xx / max(1, w)
    centre = float(t)  # 0..1
    band = np.exp(-((coord - centre) ** 2) / (2 * 0.035 ** 2))
    add = band * mask * strength * 255.0
    col = np.array(color, dtype=np.float32)
    out = arr + add[..., None] * (col / 255.0)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def rhythm_phase(frame: int, start: int, fps: int, hz: float) -> tuple[float, bool]:
    """Return (phase 0..1, peak?) for a rhythm window. Peak when phase crosses 0."""
    if hz <= 0:
        return 0.0, False
    t = (frame - start) / max(1, fps)
    phase = (t * hz) % 1.0
    prev = ((frame - 1 - start) / max(1, fps) * hz) % 1.0 if frame > start else 1.0
    peak = frame == start or phase < prev
    return phase, peak
