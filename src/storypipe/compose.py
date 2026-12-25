"""Deterministic scene composition: plan shot + frame state -> SVG. Camera presets come from the series project."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import math

from . import raster
from . import rigmotion as rm
from .errors import StoryPipeError
from .svgsafe import append_parts, read_svg, tag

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
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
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


def posed_body_box(a: dict, sa: dict | None, library, W: int, H: int, project=None, pose_info: dict | None = None):
    """World-space body extent expanded by posed hand/wrist anchors when skeleton + frame state are available.

    Static body_box alone misses outstretched / foreshortened hands (coverage false negatives). When ``pose_info`` is
    already available from compose (``pose_actor`` result), it is reused — no second full character compose.
    Missing pose/skeleton falls back to body_box.
    """
    rig = library.rig(a["rig"])
    base = body_box(a, rig, W, H)
    if pose_info is None and (not sa or not rm.has_skeleton(rig) or project is None):
        return base
    info = pose_info
    if info is None:
        try:
            info = pose_actor(ET.Element(tag("g")), a, sa, "ext", project, library, None)
        except Exception:
            return base
    xs, ys = [base[0], base[2]], [base[1], base[3]]
    pad = 36.0 * float(a.get("scale") or 1.0)
    res = info.get("res") or {}
    # hands + wrists cover outstretched and foreshortened limbs (anchor_world applies pose matrices)
    names = sorted(set(res.get("hands") or {}) | set(res.get("wrists") or {}))
    for name in names:
        aw = anchor_world(info, name)
        if aw is None:
            continue
        xs.extend([aw[0] - pad, aw[0] + pad])
        ys.extend([aw[1] - pad, aw[1] + pad])
    return [min(xs), min(ys), max(xs), max(ys)]


def screen_body_boxes(shot, cam, library, W, H, state=None, project=None, posed: dict | None = None):
    """On-screen body boxes. When state+project are given, uses posed extents (hands/wrists) per actor.

    Pass ``posed`` (instance_id -> pose_actor result from the same compose pass) to avoid a second character compose.
    """
    by_st = {x["instance_id"]: x for x in (state or {}).get("actors", [])}
    out = {}
    for a in shot["actors"]:
        iid = a["instance_id"]
        info = (posed or {}).get(iid)
        if state and project:
            bb = posed_body_box(a, by_st.get(iid), library, W, H, project, pose_info=info)
        else:
            bb = body_box(a, library.rig(a["rig"]), W, H)
        out[iid] = box_to_screen(cam, W, H, bb)
    return out


def compose_svg(shot: dict, state: dict, cam: dict, project, library, used: set | None = None,
                posed_out: dict | None = None, layers_out: dict | None = None, props_out: dict | None = None) -> bytes:
    fm = project.fmt
    W, H = fm["width"], fm["height"]
    shot = {**shot, "_frame": int(state.get("frame", 0))}  # (0.8) raster sequences pick their image by frame
    root = ET.Element(tag("svg"), {"viewBox": f"0 0 {W} {H}", "width": str(W), "height": str(H)})
    ET.SubElement(root, tag("rect"), {"width": str(W), "height": str(H), "fill": "#000"})

    def add(parent, aid, prefix, transform=None, shown_at=None):
        e, p = library.resolve(aid)
        if used is not None:
            used.add(aid)
        g = ET.SubElement(parent, tag("g"), {"transform": transform} if transform else {})
        if e.get("raster"):  # (0.8) typed raster layer / prop: engine-made <image> of the verified PNG (sequence frame)
            frame = int(state.get("frame", 0))
            if e["raster"].get("shot_local"):
                frame = int(state["shot_frame"])
            if shown_at is not None and e["raster"].get("start_on_show"):
                frame = max(0, frame - shown_at)
            starts = state.get("sequence_starts") or {}
            start = starts.get(aid)
            if start is None and "/" in aid:
                parts = aid.split("/")
                start = starts.get(parts[1])
                if start is None:
                    start = starts.get(aid.split("/", 1)[1])
            g.append(raster.image_element(library, e, frame, prefix, start))
        else:
            append_parts(g, p, prefix)
        return g

    outer = root
    tm = tilt_matrix(cam, W, H)
    if not rm.is_identity(tm):
        outer = ET.SubElement(root, tag("g"), {"transform": rm.svg(tm)})
    world = ET.SubElement(outer, tag("g"), {"transform": f"translate({cam['tx']} {cam['ty']}) scale({cam['zoom']})"})
    bg = shot["background"]
    if bg:
        par = (cam.get("vertical") or {}).get("parallax", 0.0)
        if par:  # (0.3) background parallax for low/high cameras: low sees more ceiling (bg shifts down), high more floor
            dy = par if cam["vertical"]["angle"] == "low" else -par
            k = 1.0 + 2.0 * abs(par) / H
            add(world, f"background/{bg['id']}/{bg['view']}/back", "bgb", rm.svg(rm.mul(rm.T(0, dy), rm.S(k, k, W / 2, H / 2))))
        else:
            add(world, f"background/{bg['id']}/{bg['view']}/back", "bgb")
    by_id = {a["instance_id"]: a for a in shot["actors"]}
    st = {a["instance_id"]: a for a in state["actors"]}
    props = [(p, prop_matrix(p, shot, library, W, H, by_id)) for p in shot["props"]]
    for i, (p, m) in enumerate(props):  # (0.3) z "back": behind every actor (set by the staging solver or the project)
        if m[0] == "world" and p["layout"].get("z") == "back":
            add(world, p["asset_id"], f"pk{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
    talk_cfg = project.data["director"].get("talk_motion")
    posed = {}
    pstates = state.get("props") or {}
    # (0.5.1) group held props by (actor, anchor) so each hand's over-layer is lifted after that hand's props.
    # (0.8.1 / SPX-20) include hold-tweens: fingers must stay in front while the prop flies into / between grips.
    held_by = {}
    for i, (p, m) in enumerate(props):
        ps = pstates.get(p.get("prop_id") or p["requested"])
        if ps and ps.get("mode") == "held":
            held_by.setdefault(ps["actor"], {}).setdefault(ps.get("anchor") or "right_hand", []).append(i)
    managed = {i for i, (p, m) in enumerate(props) if (p.get("prop_id") or p["requested"]) in pstates}
    owned = {}
    for n, a in enumerate(shot["actors"]):
        rig = library.rig(a["rig"])
        attach = lambda p: (p["layout"].get("attach", "speaker") in (a["instance_id"],) or
                            (p["layout"].get("attach", "speaker") == "speaker" and shot["speaker"] == a["instance_id"]) or
                            (p["layout"].get("attach") == "focus" and shot["focus"] == a["instance_id"]))
        for i, (p, m) in enumerate(props):
            if i not in managed and m[0] == "world" and attach(p) and p["layout"].get("z", "front") == "behind":
                add(world, p["asset_id"], f"p{n}_{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
        sa = next(x for x in state["actors"] if x["instance_id"] == a["instance_id"])
        sa = {**sa, "frame": int(state.get("frame", 0))}
        before = {id(c) for c in world}
        posed[a["instance_id"]] = pose_actor(world, a, sa, f"a{n}", project, library, used, talk_cfg)
        for anchor, indices in held_by.get(a["instance_id"], {}).items():
            # (0.4) props in hand ride with the holder (drawn in front of it); lift that hand's over after its props
            for i in indices:
                p = props[i][0]
                if p["layout"].get("z", "front") != "behind_holder":
                    draw_prop(world, p, pstates[p.get("prop_id") or p["requested"]], shot, project, library, used, posed, by_id, f"ph{n}_{i}", props[i][1], props_out)
                else:
                    ins = posed[a["instance_id"]]["group"]
                    parent = world
                    gtmp = ET.Element(tag("g"))
                    draw_prop(gtmp, p, pstates[p.get("prop_id") or p["requested"]], shot, project, library, used, posed, by_id, f"ph{n}_{i}", props[i][1], props_out)
                    parent.insert(list(parent).index(ins), gtmp)
            if any(props[i][0]["layout"].get("z", "front") != "behind_holder" for i in indices):
                lift_hand_over(world, posed[a["instance_id"]]["group"], hand=anchor)
        owned[a["instance_id"]] = [c for c in world if id(c) not in before]  # figure + its held props + lifted hand overs
        for i, (p, m) in enumerate(props):
            if i not in managed and m[0] == "world" and attach(p) and p["layout"].get("z", "front") not in ("behind", "back", "foreground"):
                add(world, p["asset_id"], f"p{n}_{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
    for i, (p, m) in enumerate(props):  # free / thrown / dropped / placed props: in front of every actor
        ps = pstates.get(p.get("prop_id") or p["requested"])
        if m[0] != "screen" and i in managed and ps and ps.get("mode") != "held" and ps.get("mode") != "hidden" \
                and not (ps.get("mode") == "layout" and p["layout"].get("z") == "foreground"):
            if ps.get("mode") == "layout":
                add(world, p["asset_id"], f"pf{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
            else:
                draw_prop(world, p, ps, shot, project, library, used, posed, by_id, f"pf{i}", m, props_out)
    if bg and library.has(f"background/{bg['id']}/{bg['view']}/foreground"):
        add(world, f"background/{bg['id']}/{bg['view']}/foreground", "bgf")
    for i, (p, m) in enumerate(props):  # (0.4.6) z "foreground": a world prop resting on the foreground layer (e.g. on a counter)
        if m[0] == "world" and p["layout"].get("z") == "foreground":
            ps = pstates.get(p.get("prop_id") or p["requested"])
            if ps is None or ps.get("mode", "layout") == "layout":
                add(world, p["asset_id"], f"pg{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
    for i, (p, m) in enumerate(props):
        if m[0] == "screen":
            ps = pstates.get(p.get("prop_id") or p["requested"], {})
            if ps.get("mode") == "hidden":
                continue
            add(root, p["asset_id"], f"ps{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})",
                shown_at=ps.get("shown_at"))
    for i, fx in enumerate(list(shot["effects"]) + [e for e in state.get("effects", []) if e not in shot["effects"]]):
        add(root, fx, f"fx{i}")
    if props_out is not None:  # (0.7) layout props (world + screen) with seat_world when authored
        for p, m in props:
            pid = p.get("prop_id") or p["requested"]
            ps = pstates.get(pid)
            if pid in props_out or (ps and ps.get("mode") == "hidden"):
                continue
            if m[0] not in ("world", "screen"):
                continue
            e = library.get(p["asset_id"])
            piv, vb = e.get("pivot") or [0, 0], e["viewBox"]
            _, sc, tx, ty = m
            gx, gy = tx + piv[0] * sc, ty + piv[1] * sc
            seat_world = None
            seat = e.get("seat_surface")
            if seat and seat.get("y") is not None:
                xs = seat.get("x") or [0, 0]
                sx, sy = (float(xs[0]) + float(xs[1])) / 2.0, float(seat["y"])
                seat_world = list(prop_local_to_world(sx, sy, gx, gy, sc, 0.0, piv))
            props_out[pid] = {"mode": "layout", "space": m[0],
                              "grip_world": [round(gx, 2), round(gy, 2)], "rot_deg": 0.0,
                              "scale": round(sc, 5), "grip_local": [float(piv[0]), float(piv[1])],
                              "box_world": [round(tx + vb[0] * sc, 1), round(ty + vb[1] * sc, 1),
                                            round(tx + (vb[0] + vb[2]) * sc, 1), round(ty + (vb[1] + vb[3]) * sc, 1)],
                              **({"seat_world": [round(seat_world[0], 2), round(seat_world[1], 2)]} if seat_world else {})}
    if posed_out is not None:
        posed_out.clear()
        posed_out.update(posed)
    if layers_out is not None:
        layers_out.clear()
        layers_out.update(root=root, chain=[outer, world] if outer is not root else [world], world=world, owned=owned,
                          order=[a["instance_id"] for a in shot["actors"]])
    return ET.tostring(root)


def figure_svg(layers: dict, iid: str) -> bytes | None:
    """(0.5.1) one actor's own figure (body, props in its hands, lifted hand overs) cut from an already composed frame
    (compose_svg layers_out), with the frame's camera and tilt but no background rect: its alpha channel is exactly the
    pixels that actor covers, dark outlines included. Reuses the composed pose; no second character compose."""
    keep = {id(c) for c in layers["owned"].get(iid) or []}
    if not keep:
        return None
    root = ET.Element(layers["root"].tag, dict(layers["root"].attrib))
    parent = root
    for node in layers["chain"]:
        parent = ET.SubElement(parent, node.tag, dict(node.attrib))
    for c in layers["world"]:
        if id(c) in keep:
            parent.append(c)
    return ET.tostring(root)


# ---------------------------------------------------------------- (0.4) posing one actor; prop placement
def _loader(library, used, aid_of, prefix):
    def load(name, *more):
        aid = aid_of(name, *more)
        if aid is None or not library.has(aid):
            return None
        if used is not None:
            used.add(aid)
        g = ET.Element(tag("g"))
        append_parts(g, library.resolve(aid)[1], f"{prefix}_{name}{'_' + '_'.join(more) if more else ''}")
        return list(g)
    return load


def pose_actor(parent, a: dict, sa: dict, pre: str, project, library, used, talk_cfg=None) -> dict:
    """Append one posed actor (base + outfit + pose/motion + attachments + eyes/mouth with gaze) to parent.
    Returns {group, A (actor matrix), W (file wrapper), res (pose matrices)}. parent may be a scratch element."""
    W_, H_ = project.fmt["width"], project.fmt["height"]
    rig = library.rig(a["rig"])
    a = actor_in_view(a, sa)
    head_view = ((sa or {}).get("view") or {}).get("head") or a["angle"]
    s, tx, ty = actor_matrix(a, rig, W_, H_)
    g = ET.SubElement(parent, tag("g"), {"transform": f"translate({tx:.2f} {ty:.2f}) scale({s:.4f})"})
    inner = ET.SubElement(g, tag("g"))
    e, pth = library.resolve(a["base"])
    if used is not None:
        used.add(a["base"])
    if e.get("raster") or __import__("storypipe.painted", fromlist=["is_painted"]).is_painted(rig, a["angle"]):
        # (0.9) painted PNG rig: layered rasters, or named parts with pivot/parent transforms
        return _pose_raster_actor(parent, g, inner, a, sa, pre, project, library, used, rig, s, tx, ty)
    gb = ET.SubElement(inner, tag("g"))
    append_parts(gb, pth, f"{pre}b")
    Wm = rm.file_wrapper(read_svg(pth))
    head_off = (0.0, 0.0)
    if head_view != a["angle"]:
        head_off = head_transplant(gb, pre, rig, a["angle"], head_view, library, used, a["rig"])
    outfit = a.get("outfit")
    if outfit:
        rm.apply_outfit(gb, f"{pre}b", rig, a["angle"], outfit,
                        _loader(library, used, lambda nm: f"character/{a['rig']}/outfit/{outfit}/{a['angle']}/{nm}", f"{pre}o"))

    def _part_aid(part, variant):
        # (SPX-21) outfit-scoped variant wins over shared rig.parts so sit/bend match the wardrobe.
        ov = rm.outfit_part_variant(rig, outfit, a["angle"], part, variant)
        if ov == "":
            return None
        if ov:
            oid = f"character/{a['rig']}/outfit/{outfit}/{a['angle']}/variant/{part}/{variant}"
            if library.has(oid):
                return oid
        view_aid = f"character/{a['rig']}/{a['angle']}/part/{part}/{variant}"
        if library.has(view_aid):
            return view_aid
        return f"character/{a['rig']}/part/{part}/{variant}"

    def part_art(part, variant):
        aid = _part_aid(part, variant)
        if not aid or not library.has(aid):
            return None
        if used is not None:
            used.add(aid)
        return list(read_svg(library.resolve(aid)[1]))

    def _apply_outfit_variant_hides(spec: dict) -> dict:
        """Rewrite pose parts whose outfit.variants entry is \"\" so apply_pose hides them."""
        if not outfit or not spec.get("parts"):
            return spec
        parts = dict(spec["parts"])
        changed = False
        for part, variant in list(parts.items()):
            if rm.outfit_part_variant(rig, outfit, a["angle"], part, variant) == "":
                parts[part] = ""
                changed = True
        return {**spec, "parts": parts} if changed else spec

    gx, gy = rig.get("ground", [150, 434])
    if rm.has_skeleton(rig):
        pz = sa.get("pose") or {}
        to_pose = pz.get("to", a.get("pose"))
        if isinstance(to_pose, dict) and isinstance(to_pose.get("spec"), dict):
            spec = dict(to_pose["spec"])
        else:
            spec = rm.blend(rm.pose_spec(rig, pz.get("from"), a["angle"]), rm.pose_spec(rig, to_pose, a["angle"]),
                            float(pz.get("w", 1.0)), swap_at_key=pz.get("swap") == "at_key", via=pz.get("via"))
        # Re-solve IK from (possibly lerped) targets so contact locks stay on the current-frame goal.
        if spec.get("ik"):
            spec = rm.resolve_ik(rig, a["angle"], spec)
        spec = apply_drift_secondary(spec, pz.get("drift"), sa.get("secondary"))
        spec = _apply_outfit_variant_hides(spec)
        mot = rm.motion(sa.get("body", []), rm.facing_of(rig, a["angle"], Wm), sa.get("talk", 0.0), talk_cfg,
                        walk_cfg=(rig.get("cycles") or {}).get("walk"))

        def glyph(shape, _rig=a["rig"]):
            aid = f"character/{_rig}/hand/{shape}"
            if not library.has(aid):
                return None
            if used is not None:
                used.add(aid)
            return list(read_svg(library.resolve(aid)[1]))
        res = rm.apply_pose(gb, f"{pre}b", rig, a["angle"], spec, mot, sa.get("hands"), glyph, part_art)
        if sa.get("part_flight"):
            from .painted import apply_svg_detach
            worn = _frozen_svg_worn(a, sa, pre, project, library, rig)
            root_tf = (worn or {}).pop("_root", None)
            apply_svg_detach(gb, f"{pre}b", sa["part_flight"], rig, a["angle"], a.get("outfit"), worn)
            _place_frozen_svg(parent, g, gb, a, sa, project, rig, root_tf)
        rm.apply_attachments(gb, f"{pre}b", rig, a["angle"], _att_loader(library, used, a["rig"]), head_angle=head_view)
        rt = rm.conj(Wm, res["root"])
        if not rm.is_identity(rt):
            inner.set("transform", rm.svg(rt))
        hm = rm.conj(Wm, res["head"])
        ovl = ET.SubElement(inner, tag("g"), {"transform": rm.svg(hm)} if not rm.is_identity(hm) else {})
    else:
        rm.apply_attachments(gb, f"{pre}b", rig, a["angle"], _att_loader(library, used, a["rig"]), head_angle=head_view)
        res = {"root": rm.I, "head": rm.I, "upper": rm.I, "hands": {}, "wrists": {}}
        pz = sa.get("pose") or {}
        spec = rm.pose_spec(rig, pz.get("to", a.get("pose")), a["angle"])
        if spec.get("parts"):
            by = {x.get("id"): x for x in gb.iter() if x.get("id")}
            for part, variant in sorted(spec["parts"].items()):
                art = part_art(part, variant)
                if art is not None and by.get(f"{pre}b_{part}") is not None:
                    rm.swap_part(by[f"{pre}b_{part}"], art)
        # (0.3.1) rigs without a skeleton still get procedural body motion as one whole-actor transform about the ground
        if sa.get("body"):
            mot = rm.motion(sa["body"], rm.facing_of(rig, a["angle"], Wm), walk_cfg=(rig.get("cycles") or {}).get("walk"))
            m = rm.mul(rm.motion_matrix(mot, gx, gy), rm.R(mot["torso"] + 0.5 * mot["head"], gx, gy))
            res = {**res, "root": m, "head": m, "upper": m}
            if not rm.is_identity(m):
                inner.set("transform", rm.svg(m))
        ovl = inner
    if head_off != (0.0, 0.0):  # (0.6) eye / mouth overlays of the head view, registered at the body view's neck
        ovl = ET.SubElement(ovl, tag("g"), {"transform": f"translate({head_off[0]:.3f} {head_off[1]:.3f})"})
    if head_view != "back":
        pre_id = f"character/{a['rig']}/{head_view}"
        eyes = sa["eyes"]
        if eyes == "blink" and not library.has(f"{pre_id}/eyes/blink"):
            eyes = a["expression"]
        gz = sa.get("gaze")
        gcfg = {**rm.GAZE_DEFAULTS, **(rig.get("gaze") or {})}
        eg = ET.SubElement(ovl, tag("g"))
        append_parts(eg, library.resolve(f"{pre_id}/eyes/{eyes}")[1], f"{pre}e")
        if used is not None:
            used.add(f"{pre_id}/eyes/{eyes}")
        mg = ET.SubElement(ovl, tag("g"))
        mouth_id = mouth_asset_id(rig, pre_id, sa.get("mood") or a["expression"], sa["viseme"], library)
        append_parts(mg, library.resolve(mouth_id)[1], f"{pre}m")
        if used is not None:
            used.add(mouth_id)
        if gz and (gz["dx"] or gz["dy"]):  # (0.4) gaze: pupils move inside the eyes; path-only eye art shifts as a whole
            fx, fy = gcfg["face_px"]
            pups = rm.gaze_pupils(eg, float(gcfg["pupil_max_r"])) if eyes != "blink" else []
            if pups:
                px, py = gcfg["pupil_px"]
                par = {c: q for q in eg.iter() for c in q}
                for el in pups:
                    q = par[el]
                    k = list(q).index(el)
                    wrap_ = ET.Element(tag("g"), {"transform": f"translate({gz['dx'] * px:.2f} {gz['dy'] * py:.2f})"})
                    q.remove(el)
                    wrap_.append(el)
                    q.insert(k, wrap_)
                eg.set("transform", f"translate({gz['dx'] * fx * 0.5:.2f} {gz['dy'] * fy * 0.5:.2f})")
            else:
                eg.set("transform", f"translate({gz['dx'] * fx * 1.3:.2f} {gz['dy'] * fy * 1.3:.2f})")
            mg.set("transform", f"translate({gz['dx'] * fx * 0.6:.2f} {gz['dy'] * fy * 0.4:.2f})")
    return {"group": g, "A": (s, tx, ty), "W": Wm, "res": res, "rig": rig, "angle": a["angle"], "head_view": head_view}


def _place_raster(parent, library, aid, prefix, used, frame=0):
    e, _p = library.resolve(aid)
    if used is not None:
        used.add(aid)
    if e.get("raster"):
        parent.append(raster.image_element(library, e, frame, prefix))
        return e
    append_parts(parent, library.resolve(aid)[1], prefix)
    return e


def _pose_raster_actor(parent, g, inner, a, sa, pre, project, library, used, rig, s, tx, ty) -> dict:
    """(0.9 / E10) painted multi-layer rig: PNG base + optional named layers, PNG eyes/mouths, pose part swaps,
    whole-figure procedural motion. SVG skeleton posing is not applied (no part ids)."""
    frame = int((sa or {}).get("frame") or 0)
    view = a["angle"]
    from .painted import is_painted, resolve as resolve_painted
    if is_painted(rig, view):
        return _pose_painted_parts(g, inner, a, sa, pre, library, used, rig, s, tx, ty, frame, view)
    gb = ET.SubElement(inner, tag("g"))
    _place_raster(gb, library, a["base"], f"{pre}b", used, frame)
    layers = ((rig.get("angles") or {}).get(view) or {}).get("layers") or rig.get("layers") or []
    pz = sa.get("pose") or {}
    spec = {}
    try:
        from . import rigmotion as _rm
        spec = _rm.pose_spec(rig, pz.get("to", a.get("pose")), view) or {}
    except Exception:
        spec = {}
    swaps = spec.get("parts") or {}
    for i, layer in enumerate(layers):
        name = layer.get("name") or f"layer{i}"
        art = layer.get("art")
        if name in swaps and swaps[name]:
            art = swaps[name] if str(swaps[name]).endswith(".png") else art
            aid_try = f"character/{a['rig']}/{view}/part/{name}/{swaps[name]}"
            if library.has(aid_try):
                _place_raster(gb, library, aid_try, f"{pre}p{i}", used, frame)
                continue
        if not art:
            continue
        aid = f"character/{a['rig']}/{view}/layer/{name}"
        if library.has(aid):
            _place_raster(gb, library, aid, f"{pre}p{i}", used, frame)
    gx, gy = rig.get("ground", [150, 434])
    res = {"root": rm.I, "head": rm.I, "upper": rm.I, "hands": {}, "wrists": {}}
    if sa.get("body"):
        mot = rm.motion(sa["body"], 0, walk_cfg=(rig.get("cycles") or {}).get("walk"))
        m = rm.mul(rm.motion_matrix(mot, gx, gy), rm.R(mot["torso"] + 0.5 * mot["head"], gx, gy))
        res = {**res, "root": m, "head": m, "upper": m}
        if not rm.is_identity(m):
            inner.set("transform", rm.svg(m))
    if view != "back":
        pre_id = f"character/{a['rig']}/{view}"
        eyes = sa.get("eyes") or a.get("expression") or "neutral"
        if eyes == "blink" and not library.has(f"{pre_id}/eyes/blink"):
            eyes = a.get("expression") or "neutral"
        if library.has(f"{pre_id}/eyes/{eyes}"):
            eg = ET.SubElement(inner, tag("g"))
            _place_raster(eg, library, f"{pre_id}/eyes/{eyes}", f"{pre}e", used, frame)
        mouth_id = mouth_asset_id(rig, pre_id, sa.get("mood") or a.get("expression") or "neutral", sa.get("viseme") or "X", library)
        if library.has(mouth_id):
            mg = ET.SubElement(inner, tag("g"))
            _place_raster(mg, library, mouth_id, f"{pre}m", used, frame)
    e = library.get(a["base"])
    vb = e.get("viewBox") or [0, 0, 300, 460]
    Wm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return {"group": g, "A": (s, tx, ty), "W": Wm, "res": res, "rig": rig, "angle": view, "head_view": view, "raster": True,
            "viewBox": vb}


def _freeze_of(flight: dict | None) -> dict | None:
    for xf in (flight or {}).values():
        if float(xf.get("detach") or 0) > 0 and xf.get("freeze"):
            return xf["freeze"]
    return None


def _frozen_painted(rig, view, flight) -> dict | None:
    snap = _freeze_of(flight)
    if not snap:
        return None
    from .painted import resolve as resolve_painted
    pz = snap.get("pose") or {}
    worn = resolve_painted(rig, view, pz.get("from"), pz.get("to"), float(pz.get("w", 1.0)),
                           None, 0, int(snap.get("frame", 0)), None, flight=None)
    return {name: part["matrix"] for name, part in worn.items()}


def _frozen_svg_worn(a, sa, pre, project, library, rig) -> dict | None:
    flight = sa.get("part_flight") or {}
    snap = _freeze_of(flight)
    if not snap:
        return None
    scratch = ET.Element(tag("g"))
    frozen_sa = {**sa, "pose": snap.get("pose") or sa.get("pose"), "body": snap.get("body") or [],
                 "part_flight": None, "painted_clip": None}
    pose_actor(scratch, a, frozen_sa, pre + "fz", project, library, None)
    prefix = f"{pre}fzb"
    from .painted import _composed_to
    worn = {}
    by_id = {el.get("id"): el for el in scratch.iter() if el.get("id")}
    group = next((el for el in scratch.iter()
                  if any((c.get("id") or "").startswith(prefix) for c in el)), None)
    if group is None:
        return None
    inner = next((el for el in scratch.iter() if group in list(el)), None)
    root_tf = inner.get("transform") if inner is not None else None
    for name, xf in flight.items():
        if float(xf.get("detach") or 0) <= 0:
            continue
        part = by_id.get(f"{prefix}_outfit_{name}")
        if part is None:
            part = by_id.get(f"{prefix}_{name}")
        if part is not None:
            worn[name] = _composed_to(part, group)
    if root_tf:
        worn["_root"] = root_tf
    return worn or None


def _place_frozen_svg(parent, g, gb, a, sa, project, rig, root_tf=None) -> None:
    """Move detached layers onto the actor placement from the detach frame."""
    snap = _freeze_of(sa.get("part_flight"))
    if not snap or snap.get("x") is None:
        return
    W_, H_ = project.fmt["width"], project.fmt["height"]
    frozen_actor = {**a, "x": snap["x"], "ground_y": snap.get("ground_y", a.get("ground_y")),
                    "scale": snap.get("scale", a.get("scale"))}
    s, tx, ty = actor_matrix(frozen_actor, rig, W_, H_)
    hold = ET.SubElement(parent, tag("g"), {"transform": f"translate({tx:.2f} {ty:.2f}) scale({s:.4f})"})
    inner = ET.SubElement(hold, tag("g"), {"transform": root_tf} if root_tf else {})
    for el in list(gb):
        if (el.get("id") or "").find("_detached_") >= 0:
            gb.remove(el)
            inner.append(el)


def _pose_painted_parts(g, inner, a, sa, pre, library, used, rig, s, tx, ty, frame, view) -> dict:
    """Draw a painted part tree. Each part is placed by its parent-chain matrix (pivot, rotate, scale, opacity)."""
    from .painted import resolve as resolve_painted
    pz = sa.get("pose") or {}
    clip = sa.get("painted_clip") or {}
    flight = sa.get("part_flight") or clip.get("flight")
    frozen = _frozen_painted(rig, view, flight)
    resolved = resolve_painted(rig, view, pz.get("from"), pz.get("to", a.get("pose")), float(pz.get("w", 1.0)),
                               clip.get("keys"), int(clip.get("t", 0)), frame,
                               (pz.get("parts") if isinstance(pz.get("parts"), dict) else None),
                               flight=flight, frozen=frozen)
    # viseme / blink swap mouth and eye parts when those parts exist
    if view != "back":
        eyes = sa.get("eyes") or "neutral"
        mouth = sa.get("viseme") or "X"
        for role, variant in (("eyes", eyes), ("mouth", mouth)):
            if role in resolved:
                aid = f"character/{a['rig']}/{view}/{role}/{variant}"
                if library.has(aid):
                    resolved[role]["art_id"] = aid
    for i, (name, part) in enumerate(resolved.items()):
        if part["opacity"] <= 0.001:
            continue
        aid = part.get("art_id") or f"character/{a['rig']}/{view}/painted/{name}"
        if not library.has(aid):
            continue
        pg = ET.SubElement(inner, tag("g"), {"transform": rm.svg(part["matrix"]),
                                             "opacity": f"{part['opacity']:.3f}"})
        _place_raster(pg, library, aid, f"{pre}{name}", used, frame)
    res = {"root": rm.I, "head": rm.I, "upper": rm.I, "hands": {}, "wrists": {}, "painted": resolved}
    return {"group": g, "A": (s, tx, ty), "W": rm.I, "res": res, "rig": rig, "angle": view, "head_view": view,
            "raster": True, "painted": resolved}


def apply_drift_secondary(spec: dict, drift: dict | None, secondary: dict | None) -> dict:
    """(0.6) moving-hold drift (torso / head degrees, root px) and secondary joint rotations added on top of the blended
    primary pose; returns the spec unchanged when neither is present."""
    if not drift and not secondary:
        return spec
    spec = dict(spec)
    for k in ("torso", "head"):
        if drift and k in drift:
            spec[k] = float(spec.get(k, 0)) + float(drift[k])
    if drift and drift.get("root"):
        r = spec.get("root", [0, 0])
        spec["root"] = [r[0] + drift["root"][0], r[1] + drift["root"][1]]
    if secondary:
        js = {n: rm.joint_values(v) for n, v in (spec.get("joints") or {}).items()}
        for n, deg in secondary.items():
            js.setdefault(n, rm.joint_values(0))["rot"] += float(deg)
        spec["joints"] = js
    return spec


def actor_in_view(a: dict, sa: dict | None) -> dict:
    """(0.6) the actor as drawn in this frame: a body view change swaps the base drawing (and the view used for facing)."""
    v = (sa or {}).get("view") or {}
    body = v.get("body") or a["angle"]
    if body == a["angle"]:
        return a
    return {**a, "angle": body, "base": f"character/{a['rig']}/{body}/base"}


def head_transplant(gb: ET.Element, pre: str, rig: dict, body_view: str, head_view: str, library, used, rig_id: str):
    """(0.6) independent head view: replace the body drawing's head part with the head part of the head view's base drawing,
    registered at the neck. Both drawings are in their own file wrapper (mirrored copies); the transplant maps
    head-view file coords -> body-view local coords: inv(W_body) . T(neck_body - neck_head) . W_head, necks in file coords.
    Returns the file-coordinate offset (for the eye / mouth overlays of the head view)."""
    sk = rig.get("skeleton") or {}
    hid = sk.get("head", "head")
    tgt = next((e for e in gb.iter() if e.get("id") == f"{pre}b_{hid}"), None)
    if tgt is None:
        raise StoryPipeError("VIEW_HEAD_PART", f"{rig_id}/{body_view}: base has no head part {hid}", stage="compose")
    aid = f"character/{rig_id}/{head_view}/base"
    if used is not None:
        used.add(aid)
    pth = library.resolve(aid)[1]
    Wh = rm.file_wrapper(read_svg(pth))
    Wb = rm.file_wrapper(read_svg(library.resolve(f"character/{rig_id}/{body_view}/base")[1]))
    tmp = ET.Element(tag("g"))
    append_parts(tmp, pth, f"{pre}b")  # same prefix: head sub-parts keep the ids attachments / anchors look up
    src = next((e for e in tmp.iter() if e.get("id") == f"{pre}b_{hid}"), None)
    if src is None:
        raise StoryPipeError("VIEW_HEAD_PART", f"{rig_id}/{head_view}: base has no head part {hid}", stage="compose")
    necks, neck = sk.get("necks") or {}, sk.get("neck", [150, 170])
    nb = rm.apply(Wb, *necks.get(body_view, neck))
    nh = rm.apply(Wh, *necks.get(head_view, neck))
    off = (nb[0] - nh[0], nb[1] - nh[1])
    m = rm.mul(rm.inv(Wb), rm.mul(rm.T(*off), Wh))
    # the transplanted head keeps the head part id so the head pose / attachments still drive it
    for c in list(tgt):
        tgt.remove(c)
    holder = ET.SubElement(tgt, tag("g"), {"transform": rm.svg(rm.mul(m, rm.parse_transform(src.get("transform"))))})
    for c in list(src):
        holder.append(c)
    tgt.attrib.pop("transform", None)
    return off


def _att_loader(library, used, rig_id):
    def load(name):
        aid = f"character/{rig_id}/attachment/{name}"
        if not library.has(aid):
            return None
        if used is not None:
            used.add(aid)
        return list(read_svg(library.resolve(aid)[1]))
    return load


def anchor_world(info: dict, name: str):
    """(world x, world y, rotation deg) of an actor anchor in this frame, or None."""
    r = rm.anchor_local(info["rig"], info["angle"], info["res"], name)
    if r is None:
        return None
    m, (x, y) = r
    full = rm.mul(info["W"], m)
    s, tx, ty = info["A"]
    wx, wy = rm.apply(full, x, y)
    ang = rm.matrix_angle(rm.mul(info["W"], rm.mul(m, rm.inv(info["W"])))) if info["W"][0] >= 0 else -rm.matrix_angle(m)
    return wx * s + tx, wy * s + ty, ang


def actor_landmarks(info: dict) -> dict:
    """(0.7) production landmarks of one posed actor in world px (design space, before camera): hands (wrist + grip, with
    rotation), rig anchors, hip, neck, ground point, joint pivots, and walk-cycle feet of the drawing shown (cycles.walk.feet
    {variant: {foot: [x, y]}}, plant {variant: foot}). Only points the rig defines; nothing is guessed."""
    rig, res, ang = info["rig"], info["res"], info["angle"]
    s, tx, ty = info["A"]
    sk = rig.get("skeleton") or {}

    def world(m, xy):
        x, y = rm.apply(rm.mul(info["W"], m), *xy)
        return [round(x * s + tx, 2), round(y * s + ty, 2)]
    out = {}
    joint_hands = {jn for jn in (res.get("joints") or {}) if jn in ("hand_r", "hand_l", "right_hand", "left_hand")}
    # Also expose common limb aliases when joint wrists exist
    if "hand_r" in (res.get("joints") or {}):
        joint_hands |= {"right_hand", "hand_r"}
    if "hand_l" in (res.get("joints") or {}):
        joint_hands |= {"left_hand", "hand_l"}
    for name in sorted(set(res.get("hands") or {}) | set(res.get("wrists") or {}) | set(rig.get("anchors") or {}) | joint_hands):
        aw = anchor_world(info, name)
        if aw is not None:
            out[name] = [round(aw[0], 2), round(aw[1], 2), round(aw[2], 2)]
    root = res.get("root", rm.I)
    if sk:
        out["hip"] = world(root, sk.get("hip", [150, 290]))
        out["neck"] = world(rm.mul(root, res.get("upper", rm.I)), (sk.get("necks") or {}).get(ang, sk.get("neck", [150, 170])))
    out["ground"] = world(root, rig.get("ground", [150, 434]))
    joints_m = res.get("joints") or {}
    sk_joints = sk.get("joints") or {}
    for jn, (m, pv) in joints_m.items():
        if pv is not None:
            out[f"joint:{jn}"] = world(rm.mul(root, m), pv)
            # Distal tip: child joint pivot if present, else a short offset past this pivot.
            # Crops that track the moving end of a bone (elbow→wrist) use joint_tip:*, not the
            # stationary pivot of the rotating joint itself (E-7 / RIG2-FINAL-03).
            child = next((cn for cn, jd in sk_joints.items() if jd.get("parent") == jn), None)
            if child and child in joints_m and joints_m[child][1] is not None:
                cm, cpv = joints_m[child]
                out[f"joint_tip:{jn}"] = world(rm.mul(root, cm), cpv)
            else:
                out[f"joint_tip:{jn}"] = world(rm.mul(root, m), (pv[0], pv[1] + 12.0))
    cyc = (rig.get("cycles") or {}).get("walk") or {}
    variant = (res.get("swapped") or {}).get(cyc.get("part", "legs"))
    for foot, xy in ((cyc.get("feet") or {}).get(variant) or {}).items():
        out[foot] = world(root, xy)
    return out


def planted_foot(info: dict) -> str | None:
    """(0.7) which foot the shown walk drawing plants (rig cycles.walk.plant {variant: foot}), or None."""
    cyc = (info["rig"].get("cycles") or {}).get("walk") or {}
    variant = (info["res"].get("swapped") or {}).get(cyc.get("part", "legs"))
    return (cyc.get("plant") or {}).get(variant) if variant else None


def _hand_over_suffixes(hand: str) -> tuple[str, ...]:
    """Anchor id → over-layer id suffixes (limb right_hand and joint hand_r share one side)."""
    aliases = {
        "right_hand": ("right_hand_over", "hand_r_over", "r_hand_over"),
        "left_hand": ("left_hand_over", "hand_l_over", "l_hand_over"),
        "hand_r": ("hand_r_over", "right_hand_over", "r_hand_over"),
        "hand_l": ("hand_l_over", "left_hand_over", "l_hand_over"),
        "r_hand": ("r_hand_over", "right_hand_over", "hand_r_over"),
        "l_hand": ("l_hand_over", "left_hand_over", "hand_l_over"),
    }
    return aliases.get(hand, (f"{hand}_over",))


def lift_hand_over(world: ET.Element, actor_group: ET.Element, hand: str | None = None) -> int:
    """(0.5) hand over-layer: hand-glyph elements with id '<prefix>_<hand>_over' (the fingers wrapping a held prop) are moved
    from the actor to the top of the world group with their composed transform, so they are drawn in front of the held prop
    that was just drawn. (0.5.1) optional hand= restricts to that anchor (e.g. right_hand) so a second held prop cannot
    cover an already-lifted over-layer. Joint-rig parts use hand_r_over / hand_l_over; both alias sets are accepted.
    Returns the number of lifted elements."""
    parents = {c: q for q in world.iter() for c in q}
    over = [e for e in actor_group.iter() if (e.get("id") or "").endswith("_over")]
    if hand:
        suffixes = _hand_over_suffixes(hand)
        over = [e for e in over if any((e.get("id") or "").endswith(sfx) for sfx in suffixes)]
    for el in over:
        m = rm.parse_transform(el.get("transform"))
        node = parents[el]
        while node is not world and node is not None:
            m = rm.mul(rm.parse_transform(node.get("transform")), m)
            node = parents.get(node)
        parents[el].remove(el)
        el.attrib.pop("transform", None)
        g = ET.SubElement(world, tag("g"), {"transform": rm.svg(m)} if not rm.is_identity(m) else {})
        g.append(el)
    return len(over)


def prop_place(p: dict, ps: dict, shot, project, library, posed, by_id, layout_m, depth=0):
    """World placement (x, y, scale, rotation) of a prop's grip point for a prop state (recursive for transition origins)."""
    lay = p["layout"]
    mode = ps.get("mode", "layout")
    if mode == "hidden" or (mode not in ("held", "layout") and "from" not in ps):
        # (0.5.1) no on-screen placement: never substitute the layout spot (a prop would fly in from it)
        raise StoryPipeError("PROP_STATE", f"{shot['shot_id'] if shot else '?'}: prop {p.get('prop_id') or p.get('requested')} "
                             f"has no placement in state {mode!r} (a hidden prop must be shown or held again first)", stage="compose")
    e = library.get(p["asset_id"])
    piv = e.get("pivot") or [0, 0]
    if mode == "layout" or depth > 12:
        _, sc, tx, ty = layout_m
        return tx + piv[0] * sc, ty + piv[1] * sc, sc, 0.0
    W_, H_ = project.fmt["width"], project.fmt["height"]
    if mode == "held":
        iid = ps["actor"]
        info = posed.get(iid) if "row" not in ps else None
        a = by_id.get(iid)
        if a is None:
            raise StoryPipeError("PROP_HOLDER", f"{shot['shot_id']}: prop holder {iid} not in shot", stage="compose")
        if info is None:  # past frame: recompute the holder's pose on a scratch tree
            info = pose_actor(ET.Element(tag("g")), a, ps["row"], "tmp", project, library, None)
        aw = anchor_world(info, ps["anchor"])
        if aw is None:
            raise StoryPipeError("PROP_ANCHOR", f"{shot['shot_id']}: {a['rig']} has no anchor {ps['anchor']} at {a['angle']}", stage="compose")
        s = info["A"][0]
        sc = float(lay.get("held_scale", lay.get("scale", 0.6))) * s
        rot = aw[2] * float(lay.get("follow_rotation", 0.0)) + float(lay.get("held_rotate", 0.0))
        x, y = aw[0], aw[1]
        if ps.get("tween"):
            fx, fy, fs, fr = prop_place(p, ps["tween"]["from"], shot, project, library, posed, by_id, layout_m, depth + 1)
            w = ps["tween"]["w"]
            return fx + (x - fx) * w, fy + (y - fy) * w, fs + (sc - fs) * w, fr + (rot - fr) * w
        return x, y, sc, rot
    origin = ps["from"]
    fx, fy, fs, fr = prop_place(p, origin, shot, project, library, posed, by_id, layout_m, depth + 1)
    if mode == "free":
        return fx, fy, fs, fr
    u = min(1.0, (ps["t"] + 1) / ps["dur"])
    if mode == "throw":
        holder = origin.get("actor")
        a = by_id.get(holder) if holder else None
        face = 1.0
        if a is not None:
            face = -1.0 if a["x"] > 0.5 else 1.0
        dx, dy = ps.get("x", 520.0 * face), ps.get("y", 260.0)
        return fx + dx * u, fy + dy * u - 420.0 * u * (1 - u), fs, fr + 540.0 * u * (1 if dx >= 0 else -1)
    if mode == "drop":
        holder = origin.get("actor")
        a = by_id.get(holder) if holder else None
        gy = (a["ground_y"] * H_) if a is not None else fy + 200
        return fx, fy + (gy - fy) * u * u, fs, fr + 30.0 * u
    if mode == "place":
        tx_, ty_ = ps["x"] * W_, ps["y"] * H_
        k = u * u * (3 - 2 * u)
        return fx + (tx_ - fx) * k, fy + (ty_ - fy) * k, fs, fr * (1 - k)
    return fx, fy, fs, fr


GRIP_RULES = ("type", "hand_shapes", "sides", "rot_range", "over")


def prop_local_to_world(lx: float, ly: float, grip_wx: float, grip_wy: float, sc: float, rot_deg: float, grip_local) -> tuple[float, float]:
    """Map a prop-local point through the same transform as draw_prop (translate grip_world · rotate · scale · −grip_local)."""
    gx, gy = float(grip_local[0]), float(grip_local[1])
    dx, dy = (lx - gx) * sc, (ly - gy) * sc
    r = math.radians(rot_deg)
    c, s = math.cos(r), math.sin(r)
    return grip_wx + c * dx - s * dy, grip_wy + s * dx + c * dy


def grip_point(p: dict, ps: dict, e: dict, frame: int = 0):
    """(0.7) the prop-art point that sits on the holder's anchor: a named grip of the prop view (hold:<a>:<anchor>:<grip>),
    else the layout grip, else the prop pivot. (0.8) a raster sequence may carry the grip per image (frame_grips)."""
    g = (ps or {}).get("grip")
    if g and e.get("raster"):
        at = (raster.frame_for(e, frame).get("grips") or {}).get(g)
        if at is not None:
            return at
    if g:
        spec = (e.get("grips") or {}).get(g)
        if not spec:
            raise StoryPipeError("PROP_GRIP", f"prop {p.get('prop_id') or p.get('requested')} has no grip {g}", stage="compose")
        return spec["at"]
    return p["layout"].get("grip") or e.get("pivot") or [0, 0]


def draw_prop(parent, p, ps, shot, project, library, used, posed, by_id, prefix, layout_m, rec: dict | None = None):
    e = library.get(p["asset_id"])
    grip = grip_point(p, ps, e, int((shot or {}).get("_frame", 0)))
    x, y, sc, rot = prop_place(p, ps, shot, project, library, posed, by_id, layout_m)
    if rec is not None:  # (0.7) landmarks: where the grip point really is in this frame (world px), no second compose
        vb = e["viewBox"]
        corners = [(x + sc * ((cx - grip[0]) * math.cos(math.radians(rot)) - (cy - grip[1]) * math.sin(math.radians(rot))),
                    y + sc * ((cx - grip[0]) * math.sin(math.radians(rot)) + (cy - grip[1]) * math.cos(math.radians(rot))))
                   for cx, cy in ((vb[0], vb[1]), (vb[0] + vb[2], vb[1]), (vb[0] + vb[2], vb[1] + vb[3]), (vb[0], vb[1] + vb[3]))]
        seat = e.get("seat_surface")
        seat_world = None
        if seat and seat.get("y") is not None:
            xs = seat.get("x") or [0, 0]
            sx, sy = (float(xs[0]) + float(xs[1])) / 2.0, float(seat["y"])
            seat_world = list(prop_local_to_world(sx, sy, x, y, sc, rot, grip))
        rec[p.get("prop_id") or p["requested"]] = {
            "mode": ps.get("mode", "layout"), "grip_world": [round(x, 2), round(y, 2)], "rot_deg": round(rot, 3), "scale": round(sc, 5),
            "grip_local": [float(grip[0]), float(grip[1])],
            "box_world": [round(min(c[0] for c in corners), 1), round(min(c[1] for c in corners), 1),
                          round(max(c[0] for c in corners), 1), round(max(c[1] for c in corners), 1)],
            **({"seat_world": [round(seat_world[0], 2), round(seat_world[1], 2)]} if seat_world else {}),
            **{k: ps[k] for k in ("actor", "anchor", "grip") if ps.get(k)}, **({"tween": True} if ps.get("tween") else {})}
        rules = {k: v for k, v in ((e.get("grips") or {}).get(ps.get("grip") or "") or {}).items() if k in GRIP_RULES}
        if rules:
            rec[p.get("prop_id") or p["requested"]]["grip_rules"] = rules
    g = ET.SubElement(parent, tag("g"), {"id": f"{prefix}_prop", "data-state": ps.get("mode", "layout"),
                                          "transform": f"translate({x:.2f} {y:.2f}) rotate({rot:.2f}) scale({sc:.4f}) translate({-grip[0]:.2f} {-grip[1]:.2f})"})
    e2, pth = library.resolve(p["asset_id"])
    if used is not None:
        used.add(p["asset_id"])
    if e2.get("raster"):
        g.append(raster.image_element(library, e2, int((shot or {}).get("_frame", 0)), prefix))
    else:
        append_parts(g, pth, prefix)
    return g


def effective_shot(sh: dict, st: dict) -> dict:
    """(0.4) the camera set-up active in this frame: a cut inside the line overrides camera/focus."""
    c = st.get("cut")
    if c is None or not sh.get("cuts"):
        return sh
    cut = sh["cuts"][c]
    out = {**sh, "camera": cut["camera"], "focus": cut.get("focus") or sh["focus"], "cut_id": cut.get("id")}
    if cut.get("background"):
        out["background"] = cut["background"]
    if cut.get("actors") is not None:
        want = set(cut["actors"])
        out["actors"] = [a for a in sh["actors"] if a["instance_id"] in want or a.get("role") in want]
    if cut.get("hide_actors"):
        hide = set(cut["hide_actors"])
        out["actors"] = [a for a in out["actors"] if a["instance_id"] not in hide and a.get("role") not in hide]
    if cut.get("props") is not None:
        wantp = set(cut["props"])
        out["props"] = [p for p in sh.get("props", []) if (p.get("prop_id") or p.get("requested")) in wantp]
    if cut.get("region_camera"):
        out["region_camera"] = cut["region_camera"]
    if cut.get("transition"):
        out["transition"] = cut["transition"]
    if cut.get("transition_ms") is not None:
        out["transition_ms"] = cut["transition_ms"]
    return out


def live_prop_focus(es: dict, st: dict, project, library) -> dict | None:
    """(0.4.6) where the insert prop really is in frame state st (held in a hand, mid-throw, placed): centre and scale in
    world px. None when the prop sits at its layout spot (the static layout solve is then exact)."""
    preset = project.data["director"]["cameras"].get(es["camera"]) or {}
    if preset.get("mode") != "prop":
        return None
    ps_ = [p for p in es["props"] if p["layout"].get("space") != "screen"]
    if not ps_:
        return None
    p = ps_[0]
    pst = (st.get("props") or {}).get(p.get("prop_id") or p["requested"])
    if not pst or pst.get("mode", "layout") in ("layout", "hidden"):
        return None
    W, H = project.fmt["width"], project.fmt["height"]
    by_id = {a["instance_id"]: a for a in es["actors"]}
    talk = project.data["director"].get("talk_motion")
    posed = {row["instance_id"]: pose_actor(ET.Element(tag("g")), by_id[row["instance_id"]], row, "cam", project, library, None, talk)
             for row in st.get("actors", []) if row["instance_id"] in by_id}
    x, y, sc, _ = prop_place(p, pst, es, project, library, posed, by_id, prop_matrix(p, es, library, W, H, by_id))
    e = library.get(p["asset_id"])
    vb = e["viewBox"]
    grip = p["layout"].get("grip") or e.get("pivot") or [0, 0]
    return {"cx": round(x + sc * (vb[0] + vb[2] / 2 - grip[0]), 3), "cy": round(y + sc * (vb[1] + vb[3] / 2 - grip[1]), 3),
            "sc": round(sc, 6)}


def setup_start_frame(tl: dict, st: dict) -> int:
    """(0.4.6) first frame of the camera set-up that frame state st belongs to (shot start, or the start of a cut)."""
    sid = tl["shots"][st["shot_index"]]
    if st.get("cut") is None:
        return sid["start_frame"]
    return next(c["start_frame"] for c in tl.get("cuts", []) if c["shot_id"] == sid["shot_id"] and c["index"] == st["cut"])


def frame_camera(sh: dict, st: dict, project, library, cache: dict, tl: dict | None = None, plan: dict | None = None):
    """(effective shot, camera incl. zoom event) for a frame state; camera solves are memoised per set-up.
    (0.4.6) an insert (camera mode prop) frames the prop where it is at the first frame of its set-up; with tl/plan given
    that frame is used whatever frame asks first, so the solve does not depend on render order."""
    es = effective_shot(sh, st)
    key = sh["shot_id"] if st.get("cut") is None else f"{sh['shot_id']}#{st['cut']}"
    if key not in cache:
        st_first = st
        if tl is not None and plan is not None:
            from .timeline import frame_state
            st_first = frame_state(tl, plan, setup_start_frame(tl, st))
        live = live_prop_focus(es, st_first, project, library) if not st_first.get("black") else None
        cache[key] = camera({**es, "prop_focus": live} if live else es, project, library)
    cam = cache[key]
    if st.get("zoom", 1.0) != 1.0:
        cam = zoom_camera(cam, st["zoom"], project.fmt["width"], project.fmt["height"])
    return es, cam

def mouth_asset_id(rig: dict, pre_id: str, mood: str, viseme: str, library) -> str:
    """(0.4.5) emotional mouth sets: rig 'mouth_set_for' maps the actor's current expression to a mouth set drawn for that
    emotion (angles.<view>.mouth_sets.<set>.<viseme>); lip-sync keeps the viseme, the set changes its emotional shape.
    Falls back to the default visemes when the rig has no set for this expression/view."""
    mset = (rig.get("mouth_set_for") or {}).get(mood)
    if mset:
        aid = f"{pre_id}/mouthset/{mset}/{viseme}"
        if library.has(aid):
            return aid
    return f"{pre_id}/mouth/{viseme}"
