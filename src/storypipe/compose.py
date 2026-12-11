"""Deterministic scene composition: plan shot + frame state -> SVG. Camera presets come from the series project."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .errors import StoryPipeError
from .svgsafe import append_parts, tag

DEFAULT_HEAD_BOX = [60, 10, 240, 200]


def actor_matrix(a: dict, rig: dict, W: int, H: int):
    gx, gy = rig.get("ground", [150, 434])
    s = a["scale"]
    return (s, a["x"] * W - gx * s, a["ground_y"] * H - gy * s)  # world = s*p + (tx,ty)


def head_box(a: dict, rig: dict, W: int, H: int):
    hb = rig["angles"][a["angle"]].get("head_box") or rig.get("head_box") or DEFAULT_HEAD_BOX
    s, tx, ty = actor_matrix(a, rig, W, H)
    return [hb[0] * s + tx, hb[1] * s + ty, hb[2] * s + tx, hb[3] * s + ty]


def prop_matrix(p: dict, shot: dict, library, W, H, actors_by_id):
    lay = p["layout"]
    e = library.get(p["asset_id"])
    ax, ay = e.get("pivot") or [0, 0]
    if lay.get("space") == "screen":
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
        fx, fy, sy = (x0 + x1) / 2, y0, head_top
    elif mode == "prop":
        ps = [p for p in shot["props"] if p["layout"].get("space") != "screen"]
        if not ps:
            raise StoryPipeError("CAMERA_NO_PROP", f"{shot['shot_id']}: insert camera needs a world prop", stage="compose")
        p = ps[0]
        _, sc, tx, ty = prop_matrix(p, shot, library, W, H, by_id)
        vb = library.get(p["asset_id"])["viewBox"]
        z = preset.get("prop_height", 700) / (vb[3] * sc)
        fx, fy, sy = tx + vb[2] * sc / 2, ty + vb[3] * sc / 2, preset.get("prop_center_y", 900)
    else:
        raise StoryPipeError("UNKNOWN_CAMERA_MODE", mode, stage="compose")
    z = max(1.0, min(z, preset.get("max_zoom", 6.0)))
    tx, ty = cx_screen - fx * z, sy - fy * z
    tx = min(0.0, max(W - W * z, tx))
    ty = min(0.0, max(H - H * z, ty))
    return {"zoom": round(z, 5), "tx": round(tx, 3), "ty": round(ty, 3), "preset": shot["camera"], "mode": mode}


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
        out[a["instance_id"]] = [round(v * cam["zoom"] + (cam["tx"] if i % 2 == 0 else cam["ty"]), 1) for i, v in enumerate(b)]
    return out


def compose_svg(shot: dict, state: dict, cam: dict, project, library, used: set | None = None) -> bytes:
    fm = project.fmt
    W, H = fm["width"], fm["height"]
    root = ET.Element(tag("svg"), {"viewBox": f"0 0 {W} {H}", "width": str(W), "height": str(H)})
    ET.SubElement(root, tag("rect"), {"width": str(W), "height": str(H), "fill": "#000"})

    def add(parent, aid, prefix, transform=None):
        e, p = library.resolve(aid)
        if used is not None:
            used.add(aid)
        g = ET.SubElement(parent, tag("g"), {"transform": transform} if transform else {})
        append_parts(g, p, prefix)
        return g

    world = ET.SubElement(root, tag("g"), {"transform": f"translate({cam['tx']} {cam['ty']}) scale({cam['zoom']})"})
    bg = shot["background"]
    if bg:
        add(world, f"background/{bg['id']}/{bg['view']}/back", "bgb")
    by_id = {a["instance_id"]: a for a in shot["actors"]}
    st = {a["instance_id"]: a for a in state["actors"]}
    props = [(p, prop_matrix(p, shot, library, W, H, by_id)) for p in shot["props"]]
    for n, a in enumerate(shot["actors"]):
        rig = library.rig(a["rig"])
        s, tx, ty = actor_matrix(a, rig, W, H)
        attach = lambda p: (p["layout"].get("attach", "speaker") in (a["instance_id"],) or
                            (p["layout"].get("attach", "speaker") == "speaker" and shot["speaker"] == a["instance_id"]) or
                            (p["layout"].get("attach") == "focus" and shot["focus"] == a["instance_id"]))
        for i, (p, m) in enumerate(props):
            if m[0] == "world" and attach(p) and p["layout"].get("z", "front") == "behind":
                add(world, p["asset_id"], f"p{n}_{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
        g = ET.SubElement(world, tag("g"), {"transform": f"translate({tx:.2f} {ty:.2f}) scale({s:.4f})"})
        add(g, a["base"], f"a{n}b")
        if a["angle"] != "back":
            pre = f"character/{a['rig']}/{a['angle']}"
            eyes = st[a["instance_id"]]["eyes"]
            if eyes == "blink" and not library.has(f"{pre}/eyes/blink"):
                eyes = a["expression"]
            add(g, f"{pre}/eyes/{eyes}", f"a{n}e")
            add(g, f"{pre}/mouth/{st[a['instance_id']]['viseme']}", f"a{n}m")
        for i, (p, m) in enumerate(props):
            if m[0] == "world" and attach(p) and p["layout"].get("z", "front") != "behind":
                add(world, p["asset_id"], f"p{n}_{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
    if bg and library.has(f"background/{bg['id']}/{bg['view']}/foreground"):
        add(world, f"background/{bg['id']}/{bg['view']}/foreground", "bgf")
    for i, (p, m) in enumerate(props):
        if m[0] == "screen":
            add(root, p["asset_id"], f"ps{i}", f"translate({m[2]:.2f} {m[3]:.2f}) scale({m[1]:.4f})")
    for i, fx in enumerate(list(shot["effects"]) + [e for e in state.get("effects", []) if e not in shot["effects"]]):
        add(root, fx, f"fx{i}")
    return ET.tostring(root)
