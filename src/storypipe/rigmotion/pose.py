"""SVG skeleton pose application, limb rewriting, and hand/part swapping."""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

from ..svgsafe import tag
from .affine import I, LIMB_RE, PT_RE, R, S, T, apply, is_identity, mul, svg
from .envelopes import motion_matrix
from .joints import _apply_joints, _wrist_of
from .specs import select_bend_parts, joint_values

def _parents(root):
    return {c: p for p in root.iter() for c in p}


def _wrap(el, parents, m):
    if is_identity(m):
        return el
    p = parents[el]
    i = list(p).index(el)
    g = ET.Element(tag("g"), {"transform": svg(m)})
    p.remove(el)
    g.append(el)
    p.insert(i, g)
    parents[el], parents[g] = g, p
    return g


LIMB_SCALES = ("upper", "reach", "hand_scale")  # (0.5) per-limb foreshortening: upper-arm / forearm length, hand size


def _rewrite_limb(el, shoulder, elbow, upper=1.0, reach=1.0):
    """Rotate a 3-point polyline limb at its first (shoulder) and middle (elbow) joints. Returns (old_wrist, new_wrist, angle).
    (0.5) upper / reach scale the upper-arm / forearm segment (a limb pointing at or away from the camera is foreshortened)."""
    res = None
    for p in el.iter(tag("path")):
        m = LIMB_RE.match(p.get("d", ""))
        if not m:
            continue
        pts = [(float(m.group(1)), float(m.group(2)))] + [(float(x), float(y)) for x, y in PT_RE.findall(m.group(3))]
        if len(pts) < 2:
            continue
        Sx, Sy = pts[0]
        rs = R(shoulder, Sx, Sy)
        e2 = apply(rs, *pts[1])
        e2 = (Sx + (e2[0] - Sx) * upper, Sy + (e2[1] - Sy) * upper)
        new = [pts[0], e2]
        if len(pts) >= 3:
            ex, ey = pts[1]
            w = apply(R(shoulder + elbow, ex, ey), *pts[2])
            new.append(((w[0] - ex) * reach + e2[0], (w[1] - ey) * reach + e2[1]))
            new += pts[3:]
        p.set("d", "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in new))
        res = (pts[-1], new[-1], shoulder + (elbow if len(pts) >= 3 else 0))
    return res


def swap_part(el: ET.Element, art) -> None:
    """(0.4) drawing change: replace the contents of a named part (keeps the part element, its id and transform)."""
    for c in list(el):
        el.remove(c)
    for c in art:
        el.append(copy.deepcopy(c))


def _tag_hand_over_ids(el: ET.Element, prefix: str, hid: str) -> None:
    """Rename bare glyph id 'over' to '<prefix>_<hid>_over' so compose.lift_hand_over can raise fingers above props."""
    for d in el.iter():
        if d.get("id") == "over":
            d.set("id", f"{prefix}_{hid}_over")


def apply_pose(g: ET.Element, prefix: str, rig: dict, angle: str, spec: dict, mot: dict, hand_override: dict,
               hand_glyph, part_art=None) -> dict:
    """Mutate the appended base parts in g (ids prefixed with prefix_). Returns {"root": M, "head": M, "W": W}
    local-coordinate matrices for the actor root and for head-attached overlays (eyes/mouth)."""
    sk = rig["skeleton"]
    al = (sk.get("aliases") or {}).get(angle, {})
    pid = lambda name: f"{prefix}_{al.get(name, name)}"
    parents = _parents(g)
    by_id = {e.get("id"): e for e in g.iter() if e.get("id")}
    wrapped = {}

    def wrap(el, m):
        wrapped[el] = m
        return _wrap(el, parents, m)
    hip = sk.get("hip", [150, 290])
    neck = sk.get("neck", [150, 170])
    gx, gy = rig.get("ground", [150, 434])
    root_xy = spec.get("root", [0, 0])
    root = mul(T(root_xy[0], root_xy[1]), motion_matrix(mot, gx, gy))
    # (0.4) drawing changes: pose 'parts' {part: variant} and the walk cycle (rig 'cycles.walk': {part, variants[]})
    # (0.8.1 / SPX-17) bend/foreshorten tables override by joint angle after authored parts
    swaps = dict(spec.get("parts") or {})
    swaps.update(select_bend_parts(rig, angle, spec.get("joints") or {}))
    cyc = (rig.get("cycles") or {}).get("walk")
    if cyc and mot.get("walk_phase") is not None and cyc.get("variants"):  # phase index into the variants (2-phase default)
        swaps[cyc.get("part", "legs")] = cyc["variants"][mot["walk_phase"] % len(cyc["variants"])]
    swapped = {}
    if swaps and part_art is not None:
        for part, variant in sorted(swaps.items()):
            el = by_id.get(pid(part))
            if el is None:
                continue
            if variant == "":  # outfit / pose may hide a part (empty variant string)
                par = parents.get(el)
                if par is not None:
                    par.remove(el)
                    swapped[part] = ""
                continue
            art = part_art(part, variant)
            if art is not None:
                swap_part(el, art)
                swapped[part] = variant
                # Joint-rig hand drawings carry bare id="over"; tag for lift_hand_over (both hands).
                if part in ("hand_r", "right_hand", "r_hand"):
                    _tag_hand_over_ids(el, prefix, "hand_r")
                elif part in ("hand_l", "left_hand", "l_hand"):
                    _tag_hand_over_ids(el, prefix, "hand_l")
    neck = (sk.get("necks") or {}).get(angle, neck)
    upper = R(float(spec.get("torso", 0)) + mot["torso"], hip[0], hip[1])
    head = mul(upper, R(float(spec.get("head", 0)) + mot["head"], neck[0], neck[1]))
    hs = spec.get("head_scale")
    if hs and (hs[0] != 1 or hs[1] != 1):  # (0.6) local head squash / stretch about the neck (eyes and mouth ride along)
        head = mul(head, S(float(hs[0]), float(hs[1]), neck[0], neck[1]))
    limbs = sk.get("limbs", {})
    hands_done = set()
    hand_m, wrists, shapes = {}, {}, {}
    for lid, ld in limbs.items():
        el = by_id.get(pid(lid))
        if el is None:
            continue
        js = (spec.get("limbs") or {}).get(lid, {})
        res = _rewrite_limb(el, float(js.get("shoulder", 0)), float(js.get("elbow", 0)),
                            float(js.get("upper", 1.0)), float(js.get("reach", 1.0))) if js else None
        hose_cfg = ld.get("cel_sleeve_hose")
        if hose_cfg is False:
            hose_cfg = None
        elif hose_cfg is True:
            hose_cfg = dict((rig.get("cel") or {}).get("sleeve_hose_defaults") or {})
        elif hose_cfg:
            hose_cfg = dict(hose_cfg)
        if hose_cfg is not None:
            from ..cel.sleeve_hose import paint_sleeve_hose_limb

            paint_sleeve_hose_limb(el, hose_cfg)
        wrap(el, upper)
        hid = ld.get("hand")
        hel = by_id.get(pid(hid)) if hid else None
        if hel is None:
            continue
        hands_done.add(hid)
        hm = upper
        if res:
            (ox, oy), (nx, ny), ang = res
            hm = mul(upper, mul(T(nx - ox, ny - oy), R(ang, ox, oy)))
            k = float(js.get("hand_scale", 1.0))
            if k != 1.0:  # (0.5) hand nearer to / farther from the camera
                hm = mul(hm, S(k, k, ox, oy))
            wrists[hid] = (ox, oy)
        else:
            wrists[hid] = _wrist_of(el)
        hand_m[hid] = hm
        shape = (hand_override or {}).get(hid) or (spec.get("hands") or {}).get(hid)
        if shape:
            shapes[hid] = shape
        if shape and hand_glyph is not None:
            inner = next((c for c in hel if c.tag == tag("g")), None)
            src = hand_glyph(shape)
            if inner is not None and src is not None:
                for c in list(inner):
                    inner.remove(c)
                tgt = inner
                if hid in (sk.get("hand_mirror") or []):
                    tgt = ET.SubElement(inner, tag("g"), {"transform": "scale(-1 1)"})
                for c in src:
                    cc = copy.deepcopy(c)
                    for d in cc.iter():  # (0.5) hand over-layer: finger art drawn in front of a held prop
                        if d.get("id") == "over":
                            d.set("id", f"{prefix}_{hid}_over")
                    tgt.append(cc)
        wrap(hel, hm)
    for part in sk.get("upper_body", ["torso", "neck"]):
        el = by_id.get(pid(part))
        if el is not None and part not in limbs and part not in hands_done and part != sk.get("head", "head"):
            wrap(el, upper)
    hel = by_id.get(pid(sk.get("head", "head")))
    if hel is not None:
        wrap(hel, head)
    joint_m = _apply_joints(sk, angle, spec, by_id, pid, parents, wrapped, {"root": I, "upper": upper, "head": head, **hand_m})
    # Joint-hierarchy hands: expose wrist pivots + apply hand channel / pose hands via glyph or part, tag overs.
    for hid in ("hand_r", "hand_l", "right_hand", "left_hand"):
        shape = (hand_override or {}).get(hid) or (spec.get("hands") or {}).get(hid)
        if shape:
            shapes[hid] = shape
        jn = "hand_r" if hid in ("hand_r", "right_hand") else "hand_l" if hid in ("hand_l", "left_hand") else None
        if jn and jn in joint_m and joint_m[jn][1] is not None:
            wrists[hid] = joint_m[jn][1]
            hand_m.setdefault(hid, joint_m[jn][0])
        if not jn or jn in hands_done:
            continue
        hel = by_id.get(pid(jn))
        if hel is None:
            continue
        # Prefer explicit hand glyph when the channel names a registered shape; else keep part-variant art.
        if shape and hand_glyph is not None:
            src = hand_glyph(shape)
            if src is not None:
                swap_part(hel, src)
                swapped[jn] = shape
        _tag_hand_over_ids(hel, prefix, jn)
        hands_done.add(jn)
        shapes.setdefault(jn, shape)
        if hid != jn and shape:
            shapes[hid] = shape
    for part in spec.get("front", []):
        el = by_id.get(pid(part))
        if el is None:
            continue
        node = el
        while parents.get(node) is not None and parents[node].get("id") is None and parents[node] is not g and parents[node].get("transform", "").startswith("matrix("):
            node = parents[node]
        top = parents.get(node)
        if top is not None:
            top.remove(node)
            top.append(node)
    out = {"root": root, "head": head, "upper": upper, "hands": hand_m, "wrists": wrists, "swapped": swapped, "hand_shapes": shapes}
    if joint_m:
        out["joints"] = joint_m
    # Authoritative joint channels applied this frame (for frame_meta / E-7 evidence).
    if spec.get("joints"):
        out["joint_angles"] = {n: joint_values(v) for n, v in spec["joints"].items()}
    return out
