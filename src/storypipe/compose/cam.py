"""Camera projection, framing, dutch tilt, and perspective warp helpers (extracted from compose.py)."""
from __future__ import annotations

import math

from .. import rigmotion as rm
from ..errors import StoryPipeError

DEFAULT_HEAD_BOX = [60, 10, 240, 200]


def actor_matrix(a: dict, rig: dict, W: int, H: int):
    gx, gy = rig.get("ground", [150, 434])
    s = a["scale"]
    return (s, a["x"] * W - gx * s, a["ground_y"] * H - gy * s)  # world = s*p + (tx,ty)


def head_box(a: dict, rig: dict, W: int, H: int):
    hb = rig["angles"][a["angle"]].get("head_box") or rig.get("head_box") or DEFAULT_HEAD_BOX
    s, tx, ty = actor_matrix(a, rig, W, H)
    return [hb[0] * s + tx, hb[1] * s + ty, hb[2] * s + tx, hb[3] * s + ty]


def body_box(a: dict, rig: dict, W: int, H: int):
    """World-space body extent of an actor (rig 'body_box' in rig px, else canvas inset by 18% each side)."""
    cv = rig.get("canvas", [0, 0, 300, 460])
    gx, gy = rig.get("ground", [150, 434])
    bb = rig.get("body_box") or [cv[0] + 0.18 * (cv[2] - cv[0]), cv[1] + 0.02 * (cv[3] - cv[1]), cv[2] - 0.18 * (cv[2] - cv[0]), gy]
    s, tx, ty = actor_matrix(a, rig, W, H)
    return [bb[0] * s + tx, bb[1] * s + ty, bb[2] * s + tx, bb[3] * s + ty]


def prop_matrix(p: dict, shot: dict, library, W, H, actors_by_id):
    lay = p["layout"]
    e = library.get(p["asset_id"])
    ax, ay = e.get("pivot") or [0, 0]
    # attach "screen" (project prop_layout) must not fall through as a fake actor id
    if lay.get("space") == "screen" or lay.get("attach") == "screen":
        sc = lay.get("scale", 1.0)
        return ("screen", sc, lay["at"][0] - ax * sc, lay["at"][1] - ay * sc)
    who = lay.get("attach", "speaker")
    iid = shot["speaker"] if who == "speaker" else shot["focus"] if who == "focus" else who
    a = actors_by_id.get(iid) or actors_by_id[shot["speaker"]]
    rig = library.rig(a["rig"])
    s, tx, ty = actor_matrix(a, rig, W, H)
    at = lay.get("at_by_angle", {}).get(a["angle"], lay.get("at", [235, 300]))
    sc = lay.get("scale", 0.6) * s
    return ("world", sc, s * at[0] + tx - ax * sc, s * at[1] + ty - ay * sc)


def camera(shot: dict, project, library) -> dict:
    """Return {zoom, tx, ty} mapping world px -> screen px. Fully determined by preset + staging."""
    fm = project.fmt
    W, H = fm["width"], fm["height"]
    preset = project.data["director"]["cameras"].get(shot["camera"])
    if preset is None:
        raise StoryPipeError("UNKNOWN_CAMERA", f"camera preset {shot['camera']} not in project", stage="compose")
    mode = preset.get("mode", "world")
    by_id = {a["instance_id"]: a for a in shot["actors"]}
    head_top = preset.get("head_top", project.data["director"].get("head_top", 600))
    cx_screen = preset.get("center_x", project.data["director"].get("center_x", W / 2))
    if mode == "world":
        z, fx, fy, sy = preset.get("zoom", 1.0), W / 2, H / 2, H / 2
        cx_screen = W / 2
    elif mode in ("head", "group"):
        ids = [shot["focus"]] if mode == "head" else [a["instance_id"] for a in shot["actors"]]
        boxes = [head_box(by_id[i], library.rig(by_id[i]["rig"]), W, H) for i in ids]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes)
        hh = max(b[3] - b[1] for b in boxes)
        z = preset.get("head_height", 400) / hh
        if mode == "group":
            z = min(z, preset.get("max_width", W - 160) / max(1.0, x1 - x0))
            if preset.get("fit") == "bodies":  # (0.3) keep every body inside the frame width
                bbs = [body_box(by_id[i], library.rig(by_id[i]["rig"]), W, H) for i in ids]
                bx0, bx1 = min(b[0] for b in bbs), max(b[2] for b in bbs)
                z = min(z, (W - 2 * preset.get("margin_px", 24)) / max(1.0, bx1 - bx0))
                fx = (bx0 + bx1) / 2
        fx, fy, sy = ((x0 + x1) / 2 if not (mode == "group" and preset.get("fit") == "bodies") else fx), y0, head_top
    elif mode == "prop":
        ps = [p for p in shot["props"] if p["layout"].get("space") != "screen"]
        if not ps:
            raise StoryPipeError("CAMERA_NO_PROP", f"{shot['shot_id']}: insert camera needs a world prop", stage="compose")
        p = ps[0]
        _, sc, tx, ty = prop_matrix(p, shot, library, W, H, by_id)
        vb = library.get(p["asset_id"])["viewBox"]
        fx, fy = tx + vb[2] * sc / 2, ty + vb[3] * sc / 2
        live = shot.get("prop_focus")  # (0.4.6) a held / thrown / placed prop is framed where it actually is
        if live:
            fx, fy, sc = live["cx"], live["cy"], live["sc"]
        z = preset.get("prop_height", 700) / (vb[3] * sc)
        sy = preset.get("prop_center_y", 900)
    else:
        raise StoryPipeError("UNKNOWN_CAMERA_MODE", mode, stage="compose")
    z = max(1.0, min(z, preset.get("max_zoom", 6.0)))
    tx, ty = cx_screen - fx * z, sy - fy * z
    tx = min(0.0, max(W - W * z, tx))
    ty = min(0.0, max(H - H * z, ty))
    cam = {"zoom": round(z, 5), "tx": round(tx, 3), "ty": round(ty, 3), "preset": shot["camera"], "mode": mode}
    tilt = float(preset.get("tilt_deg", 0) or 0)
    if tilt:
        cam["tilt_deg"] = tilt
    vert = preset.get("vertical")
    if vert and vert.get("angle") in ("low", "high"):
        cam["vertical"] = {"angle": vert["angle"], "strength": float(vert.get("strength", 0.14)),
                           "parallax": float(vert.get("parallax", 0.0))}
    return cam


def tilt_matrix(cam: dict, W: int, H: int):
    """(0.3) dutch tilt about the screen centre, scaled so the rotated world still covers the frame."""
    t = cam.get("tilt_deg", 0.0)
    if not t:
        return rm.I
    r = abs(math.radians(t))
    k = math.cos(r) + max(W / H, H / W) * math.sin(r)
    return rm.mul(rm.R(t, W / 2, H / 2), rm.S(k, k, W / 2, H / 2))


def warp_quad(cam: dict, W: int, H: int):
    """(0.3) low/high camera: input-space quad sampled for the output frame corners (TL, TR, BR, BL) or None.
    low  = bottom of the frame magnified (feet near the lens, verticals converge upwards);
    high = top magnified (heads near the lens, verticals converge downwards). No pixels outside the frame are sampled."""
    v = cam.get("vertical")
    if not v:
        return None
    s = v["strength"] * W / 2
    if v["angle"] == "low":
        return [(0, 0), (W, 0), (W - s, H), (s, H)]
    return [(s, 0), (W - s, 0), (W, H), (0, H)]


def homography(src, dst):
    """3x3 H with dst ~ H.src for 4 point pairs (pure python Gaussian elimination)."""
    A, bv = [], []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); bv.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); bv.append(v)
    n = 8
    M = [row[:] + [bv[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r_: abs(M[r_][c]))
        M[c], M[p] = M[p], M[c]
        for r_ in range(n):
            if r_ != c and M[r_][c]:
                k = M[r_][c] / M[c][c]
                M[r_] = [a - k * b for a, b in zip(M[r_], M[c])]
    h = [M[i][n] / M[i][i] for i in range(n)]
    return [[h[0], h[1], h[2]], [h[3], h[4], h[5]], [h[6], h[7], 1.0]]


def warp_coeffs(cam: dict, W: int, H: int):
    """PIL PERSPECTIVE coefficients (output -> input) or None."""
    q = warp_quad(cam, W, H)
    if q is None:
        return None
    Hm = homography([(0, 0), (W, 0), (W, H), (0, H)], q)
    return [Hm[0][0], Hm[0][1], Hm[0][2], Hm[1][0], Hm[1][1], Hm[1][2], Hm[2][0], Hm[2][1]]


def post_ops(cam: dict, W: int, H: int):
    """Raster post-ops recorded in the frame key (resolution independent: given as normalised warp)."""
    v = cam.get("vertical")
    return {"warp": {"angle": v["angle"], "strength": v["strength"]}} if v else None


def to_screen(cam: dict, W: int, H: int, x: float, y: float):
    """World px -> final screen px (camera, tilt, perspective warp)."""
    x, y = x * cam["zoom"] + cam["tx"], y * cam["zoom"] + cam["ty"]
    x, y = rm.apply(tilt_matrix(cam, W, H), x, y)
    q = warp_quad(cam, W, H)
    if q is not None:
        Hm = homography(q, [(0, 0), (W, 0), (W, H), (0, H)])
        d = Hm[2][0] * x + Hm[2][1] * y + 1.0
        x, y = (Hm[0][0] * x + Hm[0][1] * y + Hm[0][2]) / d, (Hm[1][0] * x + Hm[1][1] * y + Hm[1][2]) / d
    return x, y


def box_to_screen(cam, W, H, b):
    pts = [to_screen(cam, W, H, x, y) for x, y in ((b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]))]
    return [round(min(p[0] for p in pts), 1), round(min(p[1] for p in pts), 1), round(max(p[0] for p in pts), 1), round(max(p[1] for p in pts), 1)]


def zoom_camera(cam: dict, m: float, W: int, H: int) -> dict:
    """camera_zoom event: scale the shot camera about the screen centre (clamped so the world still covers the frame)."""
    z = max(1.0, cam["zoom"] * m)
    k = z / cam["zoom"]
    tx = W / 2 - (W / 2 - cam["tx"]) * k
    ty = H / 2 - (H / 2 - cam["ty"]) * k
    tx = min(0.0, max(W - W * z, tx))
    ty = min(0.0, max(H - H * z, ty))
    return {**cam, "zoom": round(z, 5), "tx": round(tx, 3), "ty": round(ty, 3), "event_zoom": m}


def screen_head_boxes(shot, cam, library, W, H):
    out = {}
    for a in shot["actors"]:
        b = head_box(a, library.rig(a["rig"]), W, H)
        if not cam.get("tilt_deg") and not cam.get("vertical"):
            out[a["instance_id"]] = [round(v * cam["zoom"] + (cam["tx"] if i % 2 == 0 else cam["ty"]), 1) for i, v in enumerate(b)]
        else:
            out[a["instance_id"]] = box_to_screen(cam, W, H, b)
    return out
