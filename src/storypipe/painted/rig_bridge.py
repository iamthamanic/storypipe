"""Engine bridges for painted_parts rigs: outfits, 2-bone arm IK, and joint/hand/wrist exports."""
from __future__ import annotations

import math

from .. import rigmotion as rm
from ..ik import _wrap180, blend_fk_ik, solve_two_bone

HAND_ALIASES: dict[str, str] = {
    "hand_r": "right_hand",
    "right_hand": "hand_r",
    "hand_l": "left_hand",
    "left_hand": "hand_l",
}
_HAND_PART_NAMES = ("hand_r", "hand_l", "right_hand", "left_hand", "hand")


def merge_painted_outfit(
    rig: dict,
    rig_name: str,
    view: str,
    outfit: str | None,
    library,
) -> tuple[dict[str, dict], dict[str, str], set[str], list[str]]:
    """Collect outfit swap/hide/add overrides for a painted_parts rig view."""
    if not outfit:
        return {}, {}, set(), []
    ov = (((rig.get("outfits") or {}).get(outfit) or {}).get("views") or {}).get(view) or {}
    extra_parts: dict[str, dict] = {}
    swap_art_ids: dict[str, str] = {}
    hidden: set[str] = set()
    used_ids: list[str] = []
    for part_name, rel in (ov.get("swap") or {}).items():
        if rel == "":
            hidden.add(part_name)
            continue
        aid = f"character/{rig_name}/outfit/{outfit}/{view}/{part_name}"
        if library.has(aid):
            swap_art_ids[part_name] = aid
            used_ids.append(aid)
    for lay in ov.get("add") or []:
        if not isinstance(lay, dict):
            continue
        nm = lay.get("name")
        if not nm:
            continue
        aid = f"character/{rig_name}/outfit/{outfit}/{view}/{nm}"
        if library.has(aid):
            pv = lay.get("pivot") or [0, 0]
            at = lay.get("at") or pv
            extra_parts[nm] = {
                "art": lay.get("art"),
                "parent": lay.get("parent"),
                "pivot": [float(pv[0]), float(pv[1])],
                "at": [float(at[0]), float(at[1])],
                "z": int(lay.get("z", 15)),
                "opacity": float(lay.get("opacity", 1.0)),
            }
            swap_art_ids[nm] = aid
            used_ids.append(aid)
    return extra_parts, swap_art_ids, hidden, used_ids


def _seg_vec(p_start: dict, p_end: dict) -> tuple[float, float]:
    pv = p_start.get("pivot") or [0, 0]
    at = p_end.get("at") or [0, 0]
    return float(at[0]) - float(pv[0]), float(at[1]) - float(pv[1])


def solve_painted_ik(
    rig: dict,
    view: str,
    pose_spec: dict,
    parts: dict[str, dict],
    fk_resolved: dict[str, dict],
) -> tuple[dict[str, float], dict[str, dict]]:
    """Solve 2-bone IK chains declared in painted_ik_chains or skeleton.ik_chains."""
    ik_targets = (pose_spec or {}).get("ik") or {}
    if not ik_targets or not isinstance(ik_targets, dict):
        return {}, {}
    chains = rig.get("painted_ik_chains") or (rig.get("skeleton") or {}).get("ik_chains") or {}
    rot_overrides: dict[str, float] = {}
    ik_report: dict[str, dict] = {}
    for cid, req in ik_targets.items():
        ch = chains.get(cid)
        if not isinstance(ch, dict) or req is None:
            continue
        spec = {"target": req, "blend": 1.0} if isinstance(req, (list, tuple)) else req
        if not isinstance(spec, dict):
            continue
        target = spec.get("target")
        blend = float(spec.get("blend", 1.0))
        if target is None or blend <= 0.0:
            continue
        pair = ch.get("parts") or ch.get("joints") or ()
        if len(pair) != 2 or pair[0] not in parts or pair[1] not in parts:
            continue
        p1_name, p2_name = str(pair[0]), str(pair[1])
        if p1_name not in fk_resolved or p2_name not in fk_resolved:
            continue
        p1, p2 = parts[p1_name], parts[p2_name]
        parent_name = p1.get("parent")
        parent_mat = fk_resolved[parent_name]["matrix"] if parent_name in fk_resolved else rm.I
        parent_deg = rm.matrix_angle(parent_mat)
        p0 = fk_resolved[p1_name]["pivot_world"]
        lengths = ch.get("lengths") or []
        dx1, dy1 = _seg_vec(p1, p2)
        L1 = float(lengths[0]) if len(lengths) >= 1 and lengths[0] else math.hypot(dx1, dy1)
        if L1 <= 0.0:
            continue
        a1_local = math.degrees(math.atan2(-dx1, dy1)) if (dx1 or dy1) else 0.0
        end_name = ch.get("end_part") or ch.get("hand")
        if end_name and end_name in parts:
            dx2, dy2 = _seg_vec(p2, parts[end_name])
            L2 = float(lengths[1]) if len(lengths) >= 2 and lengths[1] else math.hypot(dx2, dy2)
            a2_local = math.degrees(math.atan2(-dx2, dy2)) if (dx2 or dy2) else a1_local
        elif len(lengths) >= 2 and lengths[1]:
            L2 = float(lengths[1])
            a2_local = a1_local
        else:
            continue
        if L2 <= 0.0:
            continue
        rest1_deg = float(ch["rest1_deg"]) if ch.get("rest1_deg") is not None else parent_deg + a1_local
        rest2_deg = float(ch["rest2_deg"]) if ch.get("rest2_deg") is not None else _wrap180(a2_local - a1_local)
        pole = int(spec.get("pole", ch.get("pole_default", 1)))
        lim1 = (spec.get("limits") or {}).get("parent") or (ch.get("limits") or {}).get("parent")
        lim2 = (spec.get("limits") or {}).get("child") or (ch.get("limits") or {}).get("child")
        sol = solve_two_bone(
            p0, L1, L2, target,
            pole=pole, limit1=lim1, limit2=lim2,
            rest1_deg=rest1_deg, rest2_deg=rest2_deg,
        )
        fk1 = _wrap180(rm.matrix_angle(fk_resolved[p1_name]["matrix"]) - parent_deg)
        fk2 = _wrap180(rm.matrix_angle(fk_resolved[p2_name]["matrix"]) - rm.matrix_angle(fk_resolved[p1_name]["matrix"]))
        blended = blend_fk_ik(fk1, fk2, sol, blend)
        rot_overrides[p1_name] = float(blended["rot1"])
        rot_overrides[p2_name] = float(blended["rot2"])
        ik_report[cid] = {**sol, "rot1": blended["rot1"], "rot2": blended["rot2"], "blend": blend, "parts": [p1_name, p2_name]}
    return rot_overrides, ik_report


def painted_pose_exports(
    resolved: dict[str, dict],
    ik_report: dict[str, dict] | None = None,
) -> dict[str, object]:
    """Expose SVG-compatible root/head/upper/hands/wrists/joints entries from resolved painted parts."""
    joints: dict[str, tuple[tuple[float, ...], tuple[float, float]]] = {
        name: (info["matrix"], (float(info["pivot"][0]), float(info["pivot"][1])))
        for name, info in resolved.items()
    }
    head = resolved["head"]["matrix"] if "head" in resolved else rm.I
    upper_entry = resolved.get("torso") or resolved.get("upper")
    upper = upper_entry["matrix"] if upper_entry else rm.I
    hands: dict[str, tuple[float, ...]] = {}
    wrists: dict[str, tuple[float, float]] = {}
    for nm in _HAND_PART_NAMES:
        if nm in resolved:
            mat = resolved[nm]["matrix"]
            pv = (float(resolved[nm]["pivot"][0]), float(resolved[nm]["pivot"][1]))
            hands[nm] = mat
            wrists[nm] = pv
            alias = HAND_ALIASES.get(nm)
            if alias and alias not in resolved:
                hands[alias] = mat
                wrists[alias] = pv
                joints[alias] = (mat, pv)
    out: dict[str, object] = {
        "root": rm.I,
        "head": head,
        "upper": upper,
        "hands": hands,
        "wrists": wrists,
        "joints": joints,
        "painted": resolved,
    }
    if ik_report:
        out["ik_report"] = ik_report
    return out
