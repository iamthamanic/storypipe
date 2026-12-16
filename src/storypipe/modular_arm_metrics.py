"""(Paket 11C) Machine-readable FK / IK metrics for modular arm proof tests."""
from __future__ import annotations

import math
from typing import Any

from . import rigmotion as rm


def segment_lengths_from_pivots(joints: dict, angle: str, chain: tuple[str, str, str]) -> tuple[float, float]:
    """True bone lengths from skeleton pivot positions (shoulder–elbow–wrist joints)."""
    j0, j1, j2 = chain

    def pv(name):
        jd = joints[name]
        p = jd.get("pivot")
        if isinstance(p, dict):
            p = p.get(angle) or p.get("front")
        return float(p[0]), float(p[1])

    a, b, c = pv(j0), pv(j1), pv(j2)
    return math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(c[0] - b[0], c[1] - b[1])


def solve_spec_pose(rig: dict, angle: str, spec: dict) -> tuple[dict, dict]:
    sk = rig.get("skeleton") or {}
    mot = {"torso": 0, "head": 0, "dx": 0, "dy": 0, "sx": 1, "sy": 1, "sc": 1}
    if spec.get("ik") and (sk.get("ik_chains") or {}):
        spec = rm.resolve_ik(rig, angle, dict(spec))
    from xml.etree import ElementTree as ET

    g = ET.Element("g")
    res = rm.apply_pose(g, "t", rig, angle, spec, mot, {}, None, None)
    return res, spec


def joint_world_xy(res: dict, name: str) -> tuple[float, float] | None:
    jm = res.get("joints") or {}
    if name not in jm:
        return None
    m, pivot = jm[name]
    if pivot is None:
        return None
    root = res.get("root") or rm.I
    full = rm.mul(root, m)
    return rm.apply(full, pivot[0], pivot[1])


def measure_arm_chain(
    rig: dict,
    angle: str,
    spec: dict,
    *,
    shoulder: str,
    elbow: str,
    wrist: str,
    target_xy: tuple[float, float] | None = None,
) -> dict[str, Any]:
    sk = rig.get("skeleton") or {}
    joints = sk.get("joints") or {}
    rest_l1, rest_l2 = segment_lengths_from_pivots(joints, angle, (shoulder, elbow, wrist))
    res, solved = solve_spec_pose(rig, angle, spec)
    s = joint_world_xy(res, shoulder)
    e = joint_world_xy(res, elbow)
    w = joint_world_xy(res, wrist)
    out: dict[str, Any] = {
        "shoulder": list(s) if s else None,
        "elbow": list(e) if e else None,
        "wrist": list(w) if w else None,
        "rest_lengths": [round(rest_l1, 4), round(rest_l2, 4)],
    }
    for rep in solved.get("ik_report") or []:
        out["ik_solver_residual_px"] = rep["residual"]
    if s and e and w:
        l1 = math.hypot(e[0] - s[0], e[1] - s[1])
        l2 = math.hypot(w[0] - e[0], w[1] - e[1])
        out["solved_lengths"] = [round(l1, 4), round(l2, 4)]
        out["length_err_frac"] = [
            abs(l1 - rest_l1) / rest_l1 if rest_l1 else 0.0,
            abs(l2 - rest_l2) / rest_l2 if rest_l2 else 0.0,
        ]
    if target_xy and w:
        out["hand_target_residual_px"] = round(math.hypot(w[0] - target_xy[0], w[1] - target_xy[1]), 4)
    return out