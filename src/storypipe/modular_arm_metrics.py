"""(Paket 11C) Machine-readable FK / IK metrics for modular arm proof tests."""
from __future__ import annotations

import math

from . import rigmotion as rm


def _pivot_xy(joints: dict, name: str, angle: str) -> tuple[float, float]:
    jd = joints[name]
    p = jd.get("pivot")
    if isinstance(p, dict):
        p = p.get(angle) or p.get("front")
    return float(p[0]), float(p[1])


def segment_lengths_from_pivots(joints: dict, angle: str, chain: tuple[str, str, str]) -> tuple[float, float]:
    """True bone lengths from skeleton pivot positions (shoulder–elbow–wrist joints)."""
    j0, j1, j2 = chain
    a, b, c = _pivot_xy(joints, j0, angle), _pivot_xy(joints, j1, angle), _pivot_xy(joints, j2, angle)
    return math.hypot(b[0] - a[0], b[1] - a[1]), math.hypot(c[0] - b[0], c[1] - b[1])


def rest_segment_angles(joints: dict, angle: str, chain: tuple[str, str, str]) -> tuple[float, float]:
    """Drawn rest directions in rigmotion R(+y) convention: parent absolute, child relative."""
    j0, j1, j2 = chain
    p0, p1, p2 = _pivot_xy(joints, j0, angle), _pivot_xy(joints, j1, angle), _pivot_xy(joints, j2, angle)

    def dir_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        return math.degrees(math.atan2(-dx, dy))

    rest1 = dir_deg(p0, p1)
    rest2 = dir_deg(p1, p2) - rest1
    return rest1, rest2


def audit_ik_poles(
    root_xy: tuple[float, float],
    lengths: tuple[float, float],
    target: tuple[float, float],
    *,
    rest1_deg: float = 0.0,
    rest2_deg: float = 0.0,
    limits: dict | None = None,
) -> dict[str, float]:
    """Solver residual for pole ±1 (SP_V3 phase 4.2: document both bend sides)."""
    from .ik import solve_two_bone

    lim = limits or {}
    out = {}
    for pole in (1, -1):
        sol = solve_two_bone(
            root_xy,
            lengths[0],
            lengths[1],
            target,
            pole=pole,
            limit1=lim.get("parent"),
            limit2=lim.get("child"),
            rest1_deg=rest1_deg,
            rest2_deg=rest2_deg,
        )
        out[f"pole_{pole}_residual_px"] = round(sol["residual"], 6)
        out[f"pole_{pole}_clamped"] = float(bool(sol["clamped"]))
    return out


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
) -> dict[str, object]:
    sk = rig.get("skeleton") or {}
    joints = sk.get("joints") or {}
    rest_l1, rest_l2 = segment_lengths_from_pivots(joints, angle, (shoulder, elbow, wrist))
    res, solved = solve_spec_pose(rig, angle, spec)
    s = joint_world_xy(res, shoulder)
    e = joint_world_xy(res, elbow)
    w = joint_world_xy(res, wrist)
    out: dict[str, object] = {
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
    ik_end = None
    for rep in solved.get("ik_report") or []:
        end = rep.get("end")
        if end:
            ik_end = (float(end[0]), float(end[1]))
            break
    if ik_end and w:
        out["ik_to_joint_wrist_px"] = round(math.hypot(w[0] - ik_end[0], w[1] - ik_end[1]), 4)
    out["joint_length_continuity_ok"] = bool(
        s and e and w and all(f <= 0.005 for f in out.get("length_err_frac") or [])
    )
    return out


# ABNAHME geometry gates (machine-readable; no hardcoded PASS in callers).
LENGTH_ERR_FRAC_MAX = 0.005
IK_SOLVER_RESIDUAL_MAX_PX = 1.0
HAND_TARGET_RESIDUAL_MAX_PX = 5.0
WRIST_OFFSET_NEGATIVE_MIN_PX = 15.0


def evaluate_geometry_gate(metrics: dict[str, object]) -> dict[str, object]:
    """Return per-check booleans from measured arm chain metrics."""
    checks: list[dict[str, object]] = []

    def add(name: str, ok: bool | None, detail: str, value: float | None = None):
        row = {"check": name, "ok": ok, "detail": detail}
        if value is not None:
            row["value"] = value
        checks.append(row)

    if not metrics.get("shoulder") or not metrics.get("elbow") or not metrics.get("wrist"):
        add("joints_present", False, "missing shoulder/elbow/wrist world positions")
        return {"ok": False, "checks": checks}

    add("joints_present", True, "shoulder, elbow, wrist solved")
    for frac in metrics.get("length_err_frac") or []:
        add(
            "bone_length_frac",
            frac <= LENGTH_ERR_FRAC_MAX,
            f"length_err_frac {frac:.6f} <= {LENGTH_ERR_FRAC_MAX}",
            frac,
        )

    ik = metrics.get("ik_solver_residual_px")
    if ik is not None:
        add(
            "ik_solver_residual_px",
            ik <= IK_SOLVER_RESIDUAL_MAX_PX,
            f"residual {ik} <= {IK_SOLVER_RESIDUAL_MAX_PX}",
            ik,
        )

    ht = metrics.get("hand_target_residual_px")
    if ht is not None:
        add(
            "hand_target_residual_px",
            ht <= HAND_TARGET_RESIDUAL_MAX_PX,
            f"hand target residual {ht} <= {HAND_TARGET_RESIDUAL_MAX_PX}",
            ht,
        )

    ok = all(c["ok"] for c in checks if c["ok"] is not None)
    return {"ok": ok, "checks": checks}


def evaluate_wrist_offset_negative(
    metrics_at_misaligned_target: dict[str, object],
    *,
    min_residual_px: float = WRIST_OFFSET_NEGATIVE_MIN_PX,
) -> dict[str, object]:
    """Negative control: asserting wrong target must fail the hand-target gate."""
    ht = metrics_at_misaligned_target.get("hand_target_residual_px")
    if ht is None:
        return {
            "ok": False,
            "checks": [{"check": "hand_target_residual_px", "ok": False, "detail": "no residual measured"}],
        }
    failed_as_expected = ht > min_residual_px
    return {
        "ok": failed_as_expected,
        "checks": [
            {
                "check": "wrist_offset_negative",
                "ok": failed_as_expected,
                "detail": f"residual {ht} > {min_residual_px} (misaligned target)",
                "value": ht,
            }
        ],
    }