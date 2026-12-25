"""Actor posing, body-box bounds, head transplant, and drift/secondary helpers."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .. import rigmotion as rm
from ..errors import StoryPipeError
from ..svgsafe import append_parts, read_svg, tag
from .cam import actor_matrix
from .raster import _frozen_svg_worn, _place_frozen_svg, _pose_raster_actor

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
            from ..painted import apply_svg_detach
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
        from .props import mouth_asset_id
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
