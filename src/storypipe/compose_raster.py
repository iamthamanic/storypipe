"""Painted/raster layer placement and detached-part freeze helpers (extracted from compose.py)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from . import raster
from . import rigmotion as rm
from .camera import actor_matrix
from .errors import StoryPipeError
from .svgsafe import append_parts, tag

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
    from .painted import is_painted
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
    except (StoryPipeError, KeyError, ValueError):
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
        from .compose import mouth_asset_id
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
    from .compose import pose_actor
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

