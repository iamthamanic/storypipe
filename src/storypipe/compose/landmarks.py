"""World-space actor landmarks, anchor transforms, planted foot, and hand-over lifting."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .. import rigmotion as rm
from ..errors import StoryPipeError
from ..svgsafe import tag
from .cam import box_to_screen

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


def posed_body_box(a: dict, sa: dict | None, library, W: int, H: int, project=None, pose_info: dict | None = None):
    """World-space body extent expanded by posed hand/wrist anchors when skeleton + frame state are available.

    Static body_box alone misses outstretched / foreshortened hands (coverage false negatives). When ``pose_info`` is
    already available from compose (``pose_actor`` result), it is reused — no second full character compose.
    Missing pose/skeleton falls back to body_box.
    """
    rig = library.rig(a["rig"])
    from . import body_box as _bb
    base = _bb(a, rig, W, H)
    if pose_info is None and (not sa or not rm.has_skeleton(rig) or project is None):
        return base
    info = pose_info
    if info is None:
        try:
            from .actor import pose_actor
            info = pose_actor(ET.Element(tag("g")), a, sa, "ext", project, library, None)
        except (StoryPipeError, KeyError, ValueError, TypeError):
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
            from . import body_box as _bb
            bb = _bb(a, library.rig(a["rig"]), W, H)
        out[iid] = box_to_screen(cam, W, H, bb)
    return out


