"""Prop placement, grip points, shot framing, and emotional mouth-set lookup."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

from .. import raster
from ..errors import StoryPipeError
from ..svgsafe import append_parts, tag
from .cam import camera, prop_matrix, zoom_camera
from .landmarks import anchor_world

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
            from .actor import pose_actor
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
    from .actor import pose_actor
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
            from ..timeline import frame_state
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
