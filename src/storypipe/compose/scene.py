"""Top-level SVG scene and isolated figure composition."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .. import raster
from .. import rigmotion as rm
from .props import prop_local_to_world
from ..svgsafe import append_parts, tag
from .actor import pose_actor
from .cam import prop_matrix, tilt_matrix
from .landmarks import lift_hand_over
from .props import draw_prop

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
        library.rig(a["rig"])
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
