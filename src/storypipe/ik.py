"""(0.8.1) Limited analytic 2-bone IK for arms/legs (SPX-02).

Solves in the same 2D art space as the rest of the rig (SVG: +y down). Joint rotations match
``rigmotion.R(deg)``: positive degrees rotate a +y rest bone toward **−x** (SVG matrix
``(cos, sin, −sin, cos)`` applied to ``(0, L)`` → ``(−L·sin, L·cos)``). No physics, no mesh, no
general IK. Inputs are rest lengths and a planar target; outputs are two joint rotations
(parent, child), a residual, and whether the target was reachable. Joint limits clamp the
analytic solution; unreachable targets are stretched to the chain maximum and reported.
"""
from __future__ import annotations

import math


def _wrap180(deg: float) -> float:
    """Principal value in (-180, 180]. Limits must see this, not a 360-degree alias."""
    return (float(deg) + 180.0) % 360.0 - 180.0


def _dir_from_rot(deg: float) -> tuple[float, float]:
    """Unit direction of a +y rest bone after ``R(deg)`` (matches ``rigmotion.R``)."""
    r = math.radians(deg)
    return (-math.sin(r), math.cos(r))


def _point_at(p0, length: float, deg: float) -> tuple[float, float]:
    dx, dy = _dir_from_rot(deg)
    return (p0[0] + length * dx, p0[1] + length * dy)


def solve_two_bone(p0, L1: float, L2: float, target, *, pole: int = 1,
                   limit1=None, limit2=None, rest1_deg: float = 0.0,
                   rest2_deg: float = 0.0) -> dict:
    """Analytic 2-bone IK aligned with ``rigmotion.R``.

    p0: root of the chain [x, y] (shoulder / hip).
    L1, L2: true segment lengths (upper / lower).
    target: end-effector goal [x, y] (wrist / ankle) in the same space as p0.
    pole: bend side (+1 / -1); chooses which of the two elbow/knee solutions.
    limit1 / limit2: optional [min_deg, max_deg] for parent and child joints
        (degrees about each segment's rest, same sign as ``R``).
    rest1_deg / rest2_deg: drawn rest angles of each segment from +y (0 = down). Joint
        outputs are absolute from +y so ``R(rot)`` on geometry drawn at that rest is correct
        when rest*_deg is 0; non-zero rest is subtracted so the applied joint channel is
        relative to the drawing.

    Returns {rot1, rot2, mid, end, residual, reachable, clamped, pole}.
    Rest pose (rest*_deg=0): both segments pointing +y (down). rot1 is the parent absolute
    rotation from +y; rot2 is the child relative bend (0 = straight continuation). Residual
    is |solved_end - target| after all clamps.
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
        # Target on the root: fold fully. Equal-length segments → min_r=0; pick a stable fold
        # direction so law-of-cosines never divides by zero.
        side0 = 1 if int(pole) >= 0 else -1
        if min_r < 1e-12:
            # Fold mid to the side; end back at root. Joint limits still apply (fully folded limbs).
            ang1 = math.radians(90.0 * side0)  # mid toward ±x via R convention
            mid = _point_at((x0, y0), L1, math.degrees(ang1))
            # Child points back to root from mid
            ang2_abs = math.atan2(-(x0 - mid[0]), (y0 - mid[1]))  # R-convention angle of mid→root
            rot1 = _wrap180(math.degrees(ang1) - float(rest1_deg))
            rot2 = _wrap180(math.degrees(ang2_abs - ang1) - float(rest2_deg))
            lim_applied = False
            if limit1 is not None:
                lo, hi = float(limit1[0]), float(limit1[1])
                if not (lo <= rot1 <= hi):
                    rot1 = max(lo, min(hi, rot1))
                    lim_applied = True
                    ang1 = math.radians(rot1 + float(rest1_deg))
                    mid = _point_at((x0, y0), L1, math.degrees(ang1))
            if limit2 is not None:
                lo, hi = float(limit2[0]), float(limit2[1])
                if not (lo <= rot2 <= hi):
                    rot2 = max(lo, min(hi, rot2))
                    lim_applied = True
            ang2_abs = ang1 + math.radians(rot2 + float(rest2_deg))
            end = _point_at(mid, L2, math.degrees(ang2_abs))
            residual = math.hypot(end[0] - tx, end[1] - ty)
            return {"rot1": rot1, "rot2": rot2, "mid": [mid[0], mid[1]], "end": [end[0], end[1]],
                    "residual": residual, "reachable": bool(not lim_applied),
                    "clamped": bool(lim_applied), "pole": side0}
        dist = min_r
        dx, dy = 0.0, 1.0  # temporary direction; pole bends off the line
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

    # Angle of root→target in R-convention: R(θ) sends +y to (−sin θ, cos θ), so
    # θ = atan2(−dx, dy). Positive θ → target on −x (left when +y is down).
    cos_a = (L1 * L1 + dist * dist - L2 * L2) / (2.0 * L1 * dist)
    cos_a = max(-1.0, min(1.0, cos_a))
    a = math.acos(cos_a)  # angle between root→target and root→mid
    target_ang = math.atan2(-dx, dy)
    side = 1 if int(pole) >= 0 else -1
    ang1 = target_ang + side * a
    mid = _point_at((x0, y0), L1, math.degrees(ang1))

    end_x = x0 + dx if clamped else tx
    end_y = y0 + dy if clamped else ty
    ang2_abs = math.atan2(-(end_x - mid[0]), (end_y - mid[1]))
    rot1 = _wrap180(math.degrees(ang1) - float(rest1_deg))
    rot2 = _wrap180(math.degrees(ang2_abs - ang1) - float(rest2_deg))
    lim_applied = False
    if limit1 is not None:
        lo, hi = float(limit1[0]), float(limit1[1])
        if not (lo <= rot1 <= hi):
            rot1 = max(lo, min(hi, rot1))
            lim_applied = True
            ang1 = math.radians(rot1 + float(rest1_deg))
            mid = _point_at((x0, y0), L1, math.degrees(ang1))
    if limit2 is not None:
        lo, hi = float(limit2[0]), float(limit2[1])
        if not (lo <= rot2 <= hi):
            rot2 = max(lo, min(hi, rot2))
            lim_applied = True
    ang2_abs = ang1 + math.radians(rot2 + float(rest2_deg))
    end = _point_at(mid, L2, math.degrees(ang2_abs))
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
            root_pivot:[x,y] | from joint pivots, pole_default, limits:{parent/child},
            rest1_deg?, rest2_deg?}}.
    targets: {chain: {target:[x,y], pole?, blend?, limits?, root?}} (local art / R space).

    Returns (pose_with_angles, reports). Re-solves every call — callers that tween contact locks
    must pass the current-frame target rather than interpolating previously solved angles alone.
    """
    out = {**pose, "limbs": dict(pose.get("limbs") or {}), "joints": dict(pose.get("joints") or {})}
    reports = []
    for name, tgt in (targets or {}).items():
        ch = (chains or {}).get(name)
        if not ch:
            reports.append({"chain": name, "error": "unknown ik chain"})
            continue
        if ch.get("_error"):
            reports.append({"chain": name, "error": ch["_error"]})
            continue
        if "target" not in tgt:
            reports.append({"chain": name, "error": "missing target"})
            continue
        L1, L2 = float(ch["lengths"][0]), float(ch["lengths"][1])
        root = tgt.get("root") or ch.get("root_pivot")
        if root is None:
            reports.append({"chain": name, "error": "missing root_pivot"})
            continue
        pole = int(tgt.get("pole", ch.get("pole_default", 1)))
        lim1 = (tgt.get("limits") or {}).get("parent") or (ch.get("limits") or {}).get("parent")
        lim2 = (tgt.get("limits") or {}).get("child") or (ch.get("limits") or {}).get("child")
        rest1 = float(tgt.get("rest1_deg", ch.get("rest1_deg", 0.0)))
        rest2 = float(tgt.get("rest2_deg", ch.get("rest2_deg", 0.0)))
        sol = solve_two_bone(root, L1, L2, tgt["target"], pole=pole, limit1=lim1, limit2=lim2,
                             rest1_deg=rest1, rest2_deg=rest2)
        w = float(tgt.get("blend", 1.0))
        if ch.get("type") == "joints":
            j1, j2 = ch["joints"][0], ch["joints"][1]
            prev1, prev2 = out["joints"].get(j1, 0), out["joints"].get(j2, 0)
            fk1 = float(joint_rot(prev1))
            fk2 = float(joint_rot(prev2))
            blended = blend_fk_ik(fk1, fk2, sol, w)
            # Preserve authored sx/sy/dx/dy (and other channels); IK only replaces rot.
            out["joints"][j1] = _merge_joint_rot(prev1, blended["rot1"])
            out["joints"][j2] = _merge_joint_rot(prev2, blended["rot2"])
        else:  # limb polyline (shoulder / elbow)
            limb = ch.get("limb") or name
            cur = out["limbs"].get(limb) or {}
            fk1, fk2 = float(cur.get("shoulder", 0)), float(cur.get("elbow", 0))
            blended = blend_fk_ik(fk1, fk2, sol, w)
            out["limbs"][limb] = {**cur, "shoulder": blended["rot1"], "elbow": blended["rot2"]}
        reports.append({"chain": name, "residual": round(sol["residual"], 6), "reachable": sol["reachable"],
                        "clamped": sol["clamped"], "blend": w, "rot1": round(blended["rot1"], 4),
                        "rot2": round(blended["rot2"], 4), "end": [round(sol["end"][0], 4), round(sol["end"][1], 4)],
                        "mid": [round(sol["mid"][0], 4), round(sol["mid"][1], 4)]})
    if reports:
        out = {**out, "ik_report": reports}
    # Preserve targets so blend() can re-solve instead of only lerping angles.
    out = {**out, "ik": dict(targets)}
    return out, reports


def joint_rot(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict) and "jaw_deg" in v and "rot" not in v:
        return float(v["jaw_deg"])
    return float((v or {}).get("rot", 0))


def _merge_joint_rot(prev, rot: float):
    """Write IK rotation while keeping additional transform channels (sx/sy/dx/dy, …)."""
    if isinstance(prev, dict):
        out = dict(prev)
        out["rot"] = float(rot)
        out.pop("jaw_deg", None)  # rot is canonical after IK
        return out
    return float(rot)


def fk_chain_end(p0, L1: float, L2: float, rot1: float, rot2: float,
                 rest1_deg: float = 0.0, rest2_deg: float = 0.0) -> dict:
    """Forward-kinematics end/mid for joint angles as applied by ``R`` (test / residual helper)."""
    mid = _point_at(p0, L1, rot1 + rest1_deg)
    end = _point_at(mid, L2, rot1 + rest1_deg + rot2 + rest2_deg)
    return {"mid": [mid[0], mid[1]], "end": [end[0], end[1]]}
