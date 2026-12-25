"""Joint ordering, pivots, outfit variants, grip anchors, and pupil gaze helpers."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET

from ..svgsafe import tag
from .affine import LIMB_RE, PT_RE, inv, I, R, S, T, is_identity, mul
from .specs import joint_values

def joint_order(joints: dict) -> list[str]:
    """(0.6) parents before children; raises ValueError on a cycle."""
    order, state = [], {}

    def visit(n):
        if state.get(n) == 2:
            return
        if state.get(n) == 1:
            raise ValueError(f"joint cycle at {n}")
        state[n] = 1
        par = (joints.get(n) or {}).get("parent", "upper")
        if par in joints:
            visit(par)
        state[n] = 2
        order.append(n)
    for n in sorted(joints):
        visit(n)
    return order


def joint_pivot(jd: dict, angle: str):
    pv = jd.get("pivot")
    if isinstance(pv, dict):
        pv = pv.get(angle)
    return pv


def _apply_joints(sk, angle, spec, by_id, pid, parents, wrapped, base_m) -> dict:
    """(0.6) rig 2.0: named parts with pivots and a parent chain (root | upper | head | hand id | another joint).
    M_joint = M_parent . T(dx, dy) . R(rot, pivot) . S(sx, sy, pivot). A part nested inside an already transformed part only gets
    the relative matrix, so nothing is transformed twice. Joints without a pivot for this view follow their parent rigidly.
    Returns {joint: (matrix, pivot)} in local art coordinates."""
    joints = sk.get("joints") or {}
    if not joints:
        return {}
    vals = spec.get("joints") or {}
    out = {}
    for name in joint_order(joints):
        jd = joints[name]
        par = jd.get("parent", "upper")
        pm = out[par][0] if par in out else base_m.get(par, base_m["upper"])
        pv = joint_pivot(jd, angle)
        m = pm
        if pv is not None:
            v = joint_values(vals.get(name, 0))
            m = mul(pm, mul(T(v["dx"], v["dy"]), mul(R(v["rot"], pv[0], pv[1]), S(v["sx"], v["sy"], pv[0], pv[1]))))
        out[name] = (m, tuple(pv) if pv is not None else None)
        el = by_id.get(pid(jd.get("part", name)))
        if el is None:
            continue
        anc = I
        if el in wrapped:
            anc = wrapped[el]
        else:
            n = parents.get(el)
            while n is not None:
                if n in wrapped:
                    anc = wrapped[n]
                    break
                n = parents.get(n)
        rel = mul(inv(anc), m)
        if not is_identity(rel):
            from .pose import _wrap
            _wrap(el, parents, rel)
        wrapped[el] = m
    return out


def _wrist_of(el):
    for p in el.iter(tag("path")):
        m = LIMB_RE.match(p.get("d", ""))
        if m:
            pts = PT_RE.findall(m.group(3))
            if pts:
                return float(pts[-1][0]), float(pts[-1][1])
    return None


def facing_of(rig: dict, angle: str, W) -> int:
    f = (rig.get("skeleton") or {}).get("facing", {}).get(angle)
    if f is None:
        f = -1 if angle.endswith("_left") else 1 if angle.endswith("_right") else 0
        if W[0] < 0:
            f = -f  # mirrored copy: local art faces the other way
    return int(f)


def outfit_part_variant(rig: dict, outfit: str | None, angle: str, part: str, variant: str):
    """(0.8.1 / SPX-21) outfit-specific part variant art path, or None to fall through to rig.parts.

    outfits.<id>.views.<view>.variants.<part>.<variant> = relative art path | \"\" (hide the part).
    When present, this wins over the shared rig parts.<part>.<variant> so sit/bend drawings match the
    selected wardrobe (Sakko / Rollkragen / Laborkittel) without a second outfit runtime.
    """
    if not outfit or not variant:
        return None
    vs = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(angle) or {}
    table = (vs.get("variants") or {}).get(part)
    if not isinstance(table, dict) or variant not in table:
        return None
    return table[variant]


def outfit_art_names(rig: dict, outfit: str, angle: str) -> list[str]:
    vs = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(angle) or {}
    names = sorted(vs.get("swap") or {}) + [l["name"] for l in vs.get("add") or []]
    for part, table in (vs.get("variants") or {}).items():
        if isinstance(table, dict):
            for variant, rel in table.items():
                if rel:  # empty string = hide; no asset to index
                    names.append(f"variant:{part}/{variant}")
    return names


# ---------------------------------------------------------------- (0.4) anchors (hands, face, ...) for props and gaze
def matrix_angle(m) -> float:
    return math.degrees(math.atan2(m[1], m[0]))


def _hand_joint_names(name: str) -> tuple[str | None, str | None]:
    """Map anchor / limb hand id → (wrist_joint, hand_part)."""
    aliases = {
        "right_hand": ("hand_r", "hand_r"), "left_hand": ("hand_l", "hand_l"),
        "hand_r": ("hand_r", "hand_r"), "hand_l": ("hand_l", "hand_l"),
        "r_hand": ("hand_r", "hand_r"), "l_hand": ("hand_l", "hand_l"),
    }
    return aliases.get(name, (None, None))


def grip_anchor_meta(rig: dict, shape: str | None) -> dict | None:
    """Metadata-only grip center/axis for a hand shape (no hardcoded geometry). From rig.grip_anchors_local
    or skeleton.grip_anchors_local. Missing shape → None (must not invent a lock PASS).

    Glyph names like grip_M_closed_front / grip_M_contact_front resolve to calibrated stems
    (contact→closed, approach/preshape→open); geometry stays in assets, only the lookup is aliased.
    """
    if not shape:
        return None
    tables = [rig.get("grip_anchors_local"), (rig.get("skeleton") or {}).get("grip_anchors_local"),
              (rig.get("hands_meta") or {}).get("grip_anchors_local")]
    stem = shape.rsplit("_", 1)[0] if shape.endswith(("_front", "_back")) else shape
    # grip_{S|M|L}_{phase} → closed/open calibration rows
    phase_alias = {"contact": "closed", "approach": "open", "preshape": "open", "closed": "closed", "open": "open"}
    candidates = [shape, stem]
    bits = stem.split("_")
    if len(bits) >= 3 and bits[0] == "grip":
        mapped = phase_alias.get(bits[2])
        if mapped:
            candidates.append(f"grip_{bits[1]}_{mapped}")
    for key in candidates:
        for table in tables:
            if isinstance(table, dict) and key in table:
                return table[key]
    return None


def _joint_matrix(joints: dict, part: str):
    """Return the posed joint matrix for part, or None if unknown / unpivoted."""
    if part not in joints:
        return None
    jm, pv = joints[part]
    if pv is None and jm is None:
        return None
    return jm


def anchor_local(rig: dict, angle: str, res: dict, name: str):
    """Local-art point + local matrix of an anchor after posing.

    Joint-hierarchy hands (hand_r / hand_l / right_hand / left_hand): the posed joint matrix transforms the
    authored rest point. Preference order for the local point:
      1. grip_anchors_local.grip_center offset from the wrist pivot (calibrated shape)
      2. anchors.<name>.at.<view> when authored (rest-space point on the hand / joint part)
      3. wrist pivot alone
    Legacy limb hands still use wrist + skeleton.grip_px. Other anchors from rig 'anchors'
    {name: {part, at: {angle: [x,y]}}} — ``part`` may be any skeleton.joints name; the joint matrix of
    that frame is applied (SPX-19). Returns (matrix, (x, y)) or None when the anchor cannot be
    transformed (missing joint / grip) — callers must not treat None as a grip-lock PASS.
    """
    an = (rig.get("anchors") or {}).get(name) or {}
    hands = res.get("hands") or {}
    joints = res.get("joints") or {}
    shapes = res.get("hand_shapes") or {}
    authored_at = (an.get("at") or {}).get(angle)
    jn, _part = _hand_joint_names(name)
    if jn and jn in joints:
        jm, pv = joints[jn]
        if pv is None:
            return None
        shape = shapes.get(name) or shapes.get(jn) or shapes.get(_part)
        meta = grip_anchor_meta(rig, shape)
        if shape and meta is None and (rig.get("grip_anchors_local") or (rig.get("skeleton") or {}).get("grip_anchors_local")):
            # Shape requested but no calibrated center → refuse (no silent grip_px stand-in).
            return None
        m = mul(res["root"], jm)
        if meta and meta.get("grip_center") is not None:
            gc = meta["grip_center"]
            return m, (float(pv[0]) + float(gc[0]), float(pv[1]) + float(gc[1]))
        if authored_at is not None:
            # Authored rest point rides the joint hierarchy (replaces static world-coord workarounds).
            return m, (float(authored_at[0]), float(authored_at[1]))
        return m, (float(pv[0]), float(pv[1]))
    if name in hands and authored_at is None:
        w = (res.get("wrists") or {}).get(name)
        if w is None:
            return None
        shape = shapes.get(name)
        meta = grip_anchor_meta(rig, shape)
        if meta and meta.get("grip_center") is not None:
            gc = meta["grip_center"]
            return mul(res["root"], hands[name]), (w[0] + float(gc[0]), w[1] + float(gc[1]))
        if shape and (rig.get("grip_anchors_local") or (rig.get("skeleton") or {}).get("grip_anchors_local")):
            return None
        grip = float((rig.get("skeleton") or {}).get("grip_px", 12))
        return mul(res["root"], hands[name]), (w[0], w[1] + grip)
    if authored_at is None:
        return None
    part = an.get("part", "root")
    # Any skeleton.joints name (not only hand aliases) must drive the anchor — SPX-19.
    jm = _joint_matrix(joints, part)
    if jm is not None:
        pm = jm
    elif part in hands:
        pm = hands[part]
    elif part == "head":
        pm = res.get("head")
    elif part in ("upper", "torso"):
        pm = res.get("upper")
    elif part == "root":
        pm = I
    else:
        # Static drawable part without a joint: rest-space point under the actor root.
        pm = I
    return mul(res["root"], pm or I), (float(authored_at[0]), float(authored_at[1]))


GAZE_DEFAULTS = {"pupil_px": [4.0, 2.5], "pupil_max_r": 6.0, "face_px": [3.0, 1.5]}


def gaze_pupils(overlay: ET.Element, max_r: float) -> list:
    """Small filled circles/ellipses of an eye overlay (pupils/irises). Empty for path-only art (then the whole eye
    overlay shifts by face_px instead)."""
    out = []
    for e in overlay.iter():
        t = e.tag.split("}")[-1]
        if t not in ("circle", "ellipse"):
            continue
        try:
            rx = float(e.get("r") or e.get("rx") or 0)
            ry = float(e.get("r") or e.get("ry") or 0)
        except ValueError:
            continue
        if 0 < max(rx, ry) <= max_r and (e.get("fill") or "") not in ("none", "", "#fff", "#ffffff"):
            out.append(e)
    return out
