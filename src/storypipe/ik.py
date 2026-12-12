"""(0.8.1) Limited analytic 2-bone IK for arms/legs (SPX-02).

Solves in the same 2D art space as the rest of the rig (SVG: +y down, +deg clockwise). No physics, no mesh, no
general IK. Inputs are rest lengths and a planar target; outputs are two joint rotations (parent, child), a residual,
and whether the target was reachable. Joint limits clamp the analytic solution; unreachable targets are stretched to
the chain maximum and reported.
"""
from __future__ import annotations

import math


def solve_two_bone(p0, L1: float, L2: float, target, *, pole: int = 1,
                   limit1=None, limit2=None) -> dict:
    """Analytic 2-bone IK.

    p0: root of the chain [x, y] (shoulder / hip).
    L1, L2: true segment lengths (upper / lower).
    target: end-effector goal [x, y] (wrist / ankle) in the same space as p0.
    pole: bend side (+1 / -1); chooses which of the two elbow/knee solutions.
    limit1 / limit2: optional [min_deg, max_deg] for parent and child joints (SVG degrees about rest along +y).

    Returns {rot1, rot2, elbow/knee xy as mid, end, residual, reachable, clamped}.
    Rest pose is both segments pointing +y (down). rot1 is the parent absolute rotation from rest; rot2 is the child
    relative bend (0 = straight). Residual is |solved_end - target| in the same units as L1/L2.
    """
    if L1 <= 0 or L2 <= 0:
        raise ValueError("segment lengths must be positive")
    x0, y0 = float(p0[0]), float(p0[1])
    tx, ty = float(target[0]), float(target[1])
    dx, dy = tx - x0, ty - y0
    dist = math.hypot(dx, dy)
    max_r, min_r = L1 + L2, abs(L1 - L2)
    reachable = min_r - 1e-9 <= dist <= max_r + 1e-9
    clamped = False
    if dist < 1e-12:
        # target on the root: fold fully in the pole direction
        dist = min_r
        dx, dy = 0.0, 1.0
        clamped = True
        reachable = False
    elif dist > max_r:
        s = max_r / dist
        dx, dy = dx * s, dy * s
        dist = max_r
        clamped = True
        reachable = False
    elif dist < min_r:
        s = min_r / dist if dist > 1e-12 else 1.0
        dx, dy = dx * s, dy * s
        dist = min_r
        clamped = True
        reachable = False
    # law of cosines: angle at parent between +y-rest and the line to target, plus interior angle
    cos_a = (L1 * L1 + dist * dist - L2 * L2) / (2.0 * L1 * dist)
    cos_a = max(-1.0, min(1.0, cos_a))
    a = math.acos(cos_a)  # angle between root→target and root→mid
    target_ang = math.atan2(dx, dy)  # 0 = +y (SVG down); atan2(x,y) so +x is +90° clockwise from +y
    side = 1 if int(pole) >= 0 else -1
    ang1 = target_ang + side * a
    mid = (x0 + L1 * math.sin(ang1), y0 + L1 * math.cos(ang1))
    ang2_abs = math.atan2(tx - mid[0] if reachable and not clamped else (x0 + dx) - mid[0],
                          ty - mid[1] if reachable and not clamped else (y0 + dy) - mid[1])
    # Prefer the stretched end when clamped
    end_x = x0 + dx if clamped else tx
    end_y = y0 + dy if clamped else ty
    ang2_abs = math.atan2(end_x - mid[0], end_y - mid[1])
    rot1 = math.degrees(ang1)  # absolute from +y rest
    rot2 = math.degrees(ang2_abs - ang1)  # relative child bend
    lim_applied = False
    if limit1 is not None:
        lo, hi = float(limit1[0]), float(limit1[1])
        if not (lo <= rot1 <= hi):
            rot1 = max(lo, min(hi, rot1))
            lim_applied = True
            ang1 = math.radians(rot1)
            mid = (x0 + L1 * math.sin(ang1), y0 + L1 * math.cos(ang1))
    if limit2 is not None:
        lo, hi = float(limit2[0]), float(limit2[1])
        if not (lo <= rot2 <= hi):
            rot2 = max(lo, min(hi, rot2))
            lim_applied = True
    ang2_abs = ang1 + math.radians(rot2)
    end = (mid[0] + L2 * math.sin(ang2_abs), mid[1] + L2 * math.cos(ang2_abs))
    residual = math.hypot(end[0] - tx, end[1] - ty)
    return {"rot1": rot1, "rot2": rot2, "mid": [mid[0], mid[1]], "end": [end[0], end[1]],
            "residual": residual, "reachable": bool(reachable and not lim_applied),
            "clamped": bool(clamped or lim_applied), "pole": side}


def blend_fk_ik(fk_rot1: float, fk_rot2: float, ik: dict, w: float) -> dict:
    """FK/IK blend: w in [0,1], 0 = pure FK, 1 = pure IK. No jump when w changes frame-to-frame if angles are continuous."""
    w = max(0.0, min(1.0, float(w)))
    r1 = fk_rot1 + (ik["rot1"] - fk_rot1) * w
    r2 = fk_rot2 + (ik["rot2"] - fk_rot2) * w
    return {**ik, "rot1": r1, "rot2": r2, "blend": w}


def apply_ik_to_pose(pose: dict, chains: dict, targets: dict) -> tuple[dict, list[dict]]:
    """Expand pose['ik'] / targets into limb or joint rotations on a copy of pose.

    chains: skeleton.ik_chains {name: {type: limb|joints, limb?, joints:[j1,j2], lengths:[L1,L2],
            root_pivot:[x,y] | from joint pivots, pole_default, limits:{j1:[lo,hi], j2:[lo,hi]}}}.
    targets: {chain: {target:[x,y], pole?, blend?, limits?}} (local art / R space).

    Returns (pose_with_angles, reports).
    """
    out = {**pose, "limbs": dict(pose.get("limbs") or {}), "joints": dict(pose.get("joints") or {})}
    reports = []
    for name, tgt in (targets or {}).items():
        ch = (chains or {}).get(name)
        if not ch:
            reports.append({"chain": name, "error": "unknown ik chain"})
            continue
        L1, L2 = float(ch["lengths"][0]), float(ch["lengths"][1])
        root = tgt.get("root") or ch.get("root_pivot")
        if root is None:
            reports.append({"chain": name, "error": "missing root_pivot"})
            continue
        pole = int(tgt.get("pole", ch.get("pole_default", 1)))
        lim1 = (tgt.get("limits") or {}).get("parent") or (ch.get("limits") or {}).get("parent")
        lim2 = (tgt.get("limits") or {}).get("child") or (ch.get("limits") or {}).get("child")
        sol = solve_two_bone(root, L1, L2, tgt["target"], pole=pole, limit1=lim1, limit2=lim2)
        w = float(tgt.get("blend", 1.0))
        if ch.get("type") == "joints":
            j1, j2 = ch["joints"][0], ch["joints"][1]
            fk1 = float(joint_rot(out["joints"].get(j1, 0)))
            fk2 = float(joint_rot(out["joints"].get(j2, 0)))
            blended = blend_fk_ik(fk1, fk2, sol, w)
            out["joints"][j1] = blended["rot1"]
            out["joints"][j2] = blended["rot2"]
        else:  # limb polyline (shoulder / elbow)
            limb = ch.get("limb") or name
            cur = out["limbs"].get(limb) or {}
            fk1, fk2 = float(cur.get("shoulder", 0)), float(cur.get("elbow", 0))
            blended = blend_fk_ik(fk1, fk2, sol, w)
            out["limbs"][limb] = {**cur, "shoulder": blended["rot1"], "elbow": blended["rot2"]}
        reports.append({"chain": name, "residual": round(sol["residual"], 6), "reachable": sol["reachable"],
                        "clamped": sol["clamped"], "blend": w, "rot1": round(blended["rot1"], 4),
                        "rot2": round(blended["rot2"], 4)})
    if reports:
        out = {**out, "ik_report": reports}
    return out, reports


def joint_rot(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict) and "jaw_deg" in v and "rot" not in v:
        return float(v["jaw_deg"])
    return float((v or {}).get("rot", 0))
