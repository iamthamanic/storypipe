"""Handhold pose authority for the experimental skinned-hand path.

Loads a validated Handhold v3 ``.pose.json`` produced by the unmodified upstream
CLI (see ``.qa/design/storypipe-hand-integration.md`` Gate 0). Does **not**
re-solve grasp with the legacy Python cylinder solver over the pose.

Optional ``solve_grip`` shells out to a pinned Handhold checkout when
``STORYPIPE_HANDHOLD_ROOT`` is set; otherwise returns the frozen fixture grip.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..errors import StoryPipeError

POSE_FORMAT = "handhold-pose"
POSE_VERSION = 3

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_ASSETS = _REPO / "experimental/procedural-hand-three/assets"


@dataclass(frozen=True)
class ValidatedGrip:
    pose: dict
    pose_path: Path
    hand_glb: Path
    prop_glb: Path
    hand_sha256: str
    prop_sha256: str
    pose_sha256: str
    handedness: str
    hand_bone: str
    stable: bool


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _quat_mul(a, b):
    """Hamilton product; quats as (x,y,z,w)."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _quat_normalize(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return (x / n, y / n, z / n, w / n)


def _quat_slerp(a, b, t: float):
    ax, ay, az, aw = _quat_normalize(a)
    bx, by, bz, bw = _quat_normalize(b)
    dot = ax * bx + ay * by + az * bz + aw * bw
    if dot < 0.0:
        bx, by, bz, bw = -bx, -by, -bz, -bw
        dot = -dot
    if dot > 0.9995:
        return _quat_normalize((
            ax + t * (bx - ax),
            ay + t * (by - ay),
            az + t * (bz - az),
            aw + t * (bw - aw),
        ))
    theta_0 = math.acos(max(-1.0, min(1.0, dot)))
    theta = theta_0 * t
    s0 = math.sin(theta_0 - theta) / math.sin(theta_0)
    s1 = math.sin(theta) / math.sin(theta_0)
    return (
        s0 * ax + s1 * bx,
        s0 * ay + s1 * by,
        s0 * az + s1 * bz,
        s0 * aw + s1 * bw,
    )


def _mat_mul(a, b):
    """4x4 column-major multiply (Three.js / glTF convention)."""
    out = [0.0] * 16
    for c in range(4):
        for r in range(4):
            out[c * 4 + r] = (
                a[0 * 4 + r] * b[c * 4 + 0]
                + a[1 * 4 + r] * b[c * 4 + 1]
                + a[2 * 4 + r] * b[c * 4 + 2]
                + a[3 * 4 + r] * b[c * 4 + 3]
            )
    return out


def _mat_decompose_trs(m: list[float]) -> tuple[list[float], tuple[float, float, float, float], list[float]]:
    """Decompose column-major TRS (uniform-ish scale) to position/quat/scale."""
    sx = math.sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]) or 1.0
    sy = math.sqrt(m[4] * m[4] + m[5] * m[5] + m[6] * m[6]) or 1.0
    sz = math.sqrt(m[8] * m[8] + m[9] * m[9] + m[10] * m[10]) or 1.0
    r = [
        m[0] / sx, m[1] / sx, m[2] / sx,
        m[4] / sy, m[5] / sy, m[6] / sy,
        m[8] / sz, m[9] / sz, m[10] / sz,
    ]
    # Rotation matrix → quaternion (shepperd)
    tr = r[0] + r[4] + r[8]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2.0
        qw = 0.25 * s
        qx = (r[5] - r[7]) / s
        qy = (r[6] - r[2]) / s
        qz = (r[1] - r[3]) / s
    elif r[0] > r[4] and r[0] > r[8]:
        s = math.sqrt(1.0 + r[0] - r[4] - r[8]) * 2.0
        qw = (r[5] - r[7]) / s
        qx = 0.25 * s
        qy = (r[3] + r[1]) / s
        qz = (r[6] + r[2]) / s
    elif r[4] > r[8]:
        s = math.sqrt(1.0 + r[4] - r[0] - r[8]) * 2.0
        qw = (r[6] - r[2]) / s
        qx = (r[3] + r[1]) / s
        qy = 0.25 * s
        qz = (r[7] + r[5]) / s
    else:
        s = math.sqrt(1.0 + r[8] - r[0] - r[4]) * 2.0
        qw = (r[1] - r[3]) / s
        qx = (r[6] + r[2]) / s
        qy = (r[7] + r[5]) / s
        qz = 0.25 * s
    pos = [m[12], m[13], m[14]]
    return pos, _quat_normalize((qx, qy, qz, qw)), [sx, sy, sz]


def _mat_lerp_rigid(a: list[float], b: list[float], t: float) -> list[float]:
    """Rigid TRS interpolation (slerp rotation + lerp translation/scale)."""
    pa, qa, sa = _mat_decompose_trs(a)
    pb, qb, sb = _mat_decompose_trs(b)
    t = max(0.0, min(1.0, float(t)))
    p = [pa[i] + (pb[i] - pa[i]) * t for i in range(3)]
    s = [sa[i] + (sb[i] - sa[i]) * t for i in range(3)]
    q = _quat_slerp(qa, qb, t)
    return _mat_from_trs(p, q, s)


def _mat_from_trs(position, quaternion, scale=(1.0, 1.0, 1.0)):
    x, y, z, w = _quat_normalize(tuple(quaternion))
    sx, sy, sz = scale
    # Rotation matrix from quat, then scale, then translation (column-major).
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    m = [
        (1 - 2 * (yy + zz)) * sx, 2 * (xy + wz) * sx, 2 * (xz - wy) * sx, 0.0,
        2 * (xy - wz) * sy, (1 - 2 * (xx + zz)) * sy, 2 * (yz + wx) * sy, 0.0,
        2 * (xz + wy) * sz, 2 * (yz - wx) * sz, (1 - 2 * (xx + yy)) * sz, 0.0,
        float(position[0]), float(position[1]), float(position[2]), 1.0,
    ]
    return m


def _mat_invert(m):
    """Invert a TRS-like 4x4 (assumes affine invertible)."""
    # Use adjugate for general 4x4; fine for our TRS matrices.
    import numpy as np

    a = np.array(m, dtype=float).reshape(4, 4, order="F")
    inv = np.linalg.inv(a)
    return inv.reshape(16, order="F").tolist()


def validate_pose(pose: dict, *, require_stable: bool = True) -> list[str]:
    errs: list[str] = []
    if pose.get("format") != POSE_FORMAT:
        errs.append(f"format must be {POSE_FORMAT}")
    if pose.get("version") != POSE_VERSION:
        errs.append(f"version must be {POSE_VERSION}")
    if pose.get("handedness") not in ("right", "left"):
        errs.append("handedness missing")
    if not pose.get("handBone"):
        errs.append("handBone missing")
    if require_stable and pose.get("stable") is not True:
        errs.append("stable must be true")
    bones = pose.get("bones") or []
    if not bones:
        errs.append("bones[] empty")
    names = set()
    for b in bones:
        n = b.get("name")
        if not n:
            errs.append("bone without name")
            continue
        if n in names:
            errs.append(f"duplicate bone {n}")
        names.add(n)
        q = b.get("quaternion")
        if not (isinstance(q, list) and len(q) == 4 and all(math.isfinite(float(v)) for v in q)):
            errs.append(f"bad quaternion on {n}")
        else:
            nn = math.sqrt(sum(float(v) * float(v) for v in q))
            if abs(nn - 1.0) > 0.05:
                errs.append(f"quaternion not unit on {n}: {nn}")
    oih = pose.get("objectInHandBone")
    if not oih or "position" not in oih or "quaternion" not in oih:
        errs.append("objectInHandBone missing")
    # Do not invent arm data when upstream left arm null.
    if "arm" in pose and pose["arm"] not in (None, {}):
        # Allowed if present; do not fabricate — just accept real values.
        pass
    return errs


def load_validated_grip(
    *,
    side: str = "right",
    assets_dir: Path | None = None,
    pose_path: Path | None = None,
) -> ValidatedGrip:
    assets = Path(assets_dir or os.environ.get("STORYPIPE_HAND_ASSETS") or _DEFAULT_ASSETS)
    hand = assets / f"webxr-{side}.glb"
    prop = assets / "medicine_bottle_calibrated.glb"
    pose_p = Path(pose_path) if pose_path else assets / "grips" / f"webxr-{side}-medicine-bottle.pose.json"
    for p, label in ((hand, "hand"), (prop, "prop"), (pose_p, "pose")):
        if not p.is_file():
            raise StoryPipeError(
                "HANDHOLD_GRIP_MISSING",
                f"missing {label} asset: {p}",
                stage="procedural.handhold_grip",
            )
    pose = json.loads(pose_p.read_text(encoding="utf-8"))
    errs = validate_pose(pose)
    if pose.get("handedness") != side:
        errs.append(f"pose handedness {pose.get('handedness')} != {side}")
    if errs:
        raise StoryPipeError(
            "HANDHOLD_POSE_INVALID",
            "; ".join(errs),
            stage="procedural.handhold_grip",
            details={"errors": errs},
        )
    return ValidatedGrip(
        pose=pose,
        pose_path=pose_p,
        hand_glb=hand,
        prop_glb=prop,
        hand_sha256=_sha256(hand),
        prop_sha256=_sha256(prop),
        pose_sha256=_sha256(pose_p),
        handedness=side,
        hand_bone=str(pose["handBone"]),
        stable=bool(pose.get("stable")),
    )


def solve_grip(
    hand_asset: Path,
    prop_asset: Path,
    grip_spec: dict | None = None,
    *,
    out_dir: Path | None = None,
) -> ValidatedGrip:
    """Small pinned CLI bridge. Requires ``STORYPIPE_HANDHOLD_ROOT`` + Node + Chrome.

    Without Handhold root, falls back to the frozen validated fixture matching
    ``grip_spec.side`` (authoring convenience — not a silent solver swap).
    """
    grip_spec = grip_spec or {}
    side = grip_spec.get("side", "right")
    root = os.environ.get("STORYPIPE_HANDHOLD_ROOT")
    if not root:
        # Fixture path: do not invent a second solver.
        return load_validated_grip(side=side)

    hh = Path(root)
    script = hh / "scripts" / "handhold.mjs"
    if not script.is_file():
        raise StoryPipeError(
            "HANDHOLD_ROOT_INVALID",
            f"STORYPIPE_HANDHOLD_ROOT missing scripts/handhold.mjs: {hh}",
            stage="procedural.handhold_grip",
        )
    out = Path(out_dir or (Path.home() / "storypipe-private/evidence-hand-integration/solve_grip_out"))
    out.mkdir(parents=True, exist_ok=True)
    cmd = [
        "node", str(script),
        "--hand", str(hand_asset),
        "--object", str(prop_asset),
        "--arm", "none",
        "--out", str(out),
        "--unreviewed",
    ]
    if grip_spec.get("grip"):
        cmd.extend(["--grip", str(grip_spec["grip"])])
    env = {**os.environ, "E2E_CHANNEL": os.environ.get("E2E_CHANNEL", "chrome")}
    r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=str(hh))
    (out / "solve_grip_stdout.txt").write_text((r.stdout or "") + "\n" + (r.stderr or ""), encoding="utf-8")
    if r.returncode != 0:
        raise StoryPipeError(
            "HANDHOLD_SOLVE_FAILED",
            f"handhold.mjs exit {r.returncode}",
            stage="procedural.handhold_grip",
            details={"stdout_tail": (r.stdout or "")[-2000:]},
            retryable=True,
        )
    poses = list(out.glob("*.pose.json"))
    if not poses:
        raise StoryPipeError("HANDHOLD_POSE_MISSING", "no .pose.json written", stage="procedural.handhold_grip")
    pose = json.loads(poses[0].read_text(encoding="utf-8"))
    errs = validate_pose(pose)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8")) if (out / "summary.json").is_file() else {}
    if summary.get("problems"):
        errs.append(f"problems={summary['problems']}")
    if not summary.get("holds", True):
        errs.append("holds=false")
    if errs:
        raise StoryPipeError("HANDHOLD_POSE_INVALID", "; ".join(errs), stage="procedural.handhold_grip")
    return ValidatedGrip(
        pose=pose,
        pose_path=poses[0],
        hand_glb=Path(hand_asset),
        prop_glb=Path(prop_asset),
        hand_sha256=_sha256(Path(hand_asset)),
        prop_sha256=_sha256(Path(prop_asset)),
        pose_sha256=_sha256(poses[0]),
        handedness=str(pose.get("handedness") or side),
        hand_bone=str(pose["handBone"]),
        stable=bool(pose.get("stable")),
    )


def blend_bones(pose: dict, *, t_hold: float) -> list[dict]:
    """Blend rest→hold bone locals. ``t_hold`` in [0,1]. Does not invent Euler angles.

    Handhold free bones on flat WebXR hierarchies export local ``position`` for the
    hold pose (see Ozbrett/handhold exporter). Rest translation is the GLB bind
    local; the renderer lerps bind→hold using ``position_blend``. Omitting
    ``position`` here was the PH-REV-2316 / issue #5 RED (quat-only transfer).
    """
    t = max(0.0, min(1.0, float(t_hold)))
    out = []
    for b in pose.get("bones") or []:
        rest = tuple(b.get("restQuaternion") or b["quaternion"])
        hold = tuple(b["quaternion"])
        q = _quat_slerp(rest, hold, t)
        entry: dict = {
            "name": b["name"],
            "quaternion": list(q),
            "restQuaternion": list(rest),
        }
        if "position" in b and b["position"] is not None:
            hold_pos = [float(x) for x in b["position"]]
            if "restPosition" in b and b["restPosition"] is not None:
                rp = [float(x) for x in b["restPosition"]]
                entry["position"] = [
                    rp[i] + (hold_pos[i] - rp[i]) * t for i in range(3)
                ]
                entry["restPosition"] = rp
                entry["position_blend"] = 1.0
            else:
                # Bind rest lives in the GLB; pass hold position + blend weight.
                entry["position"] = hold_pos
                entry["position_blend"] = t
        out.append(entry)
    return out


def sample_skinned_clip(
    grip: ValidatedGrip,
    *,
    n_frames: int = 48,
    fps: int = 24,
    approach_away_radial: bool = False,
) -> list[dict]:
    """Phases approach→release with stable objectInHandBone while linked.

    Transform invariant while holding:
    ``T_world_prop = T_world_handBone @ T_handBone_prop``.
    """
    from .motion import DEFAULT_PHASES, _phase_at, _smooth

    pose = grip.pose
    oih = pose["objectInHandBone"]
    oar = pose.get("objectAtRest") or {
        "position": [0.0, 0.0, 0.0],
        "quaternion": [0.0, 0.0, 0.0, 1.0],
        "scale": [1, 1, 1],
    }

    # Handhold solved against objectAtRest (often tilted). Keep that relative grip,
    # then rigidly map the pair onto an upright table fixture at the origin so the
    # skinned contact still matches the validated solve (issue #6).
    prop_rest = _mat_from_trs([0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0], [1, 1, 1])
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    t_oih_inv = _mat_invert(t_oih)
    prop_at_solve = _mat_from_trs(
        oar["position"], oar["quaternion"], oar.get("scale", [1, 1, 1])
    )
    hand_at_solve = _mat_mul(prop_at_solve, t_oih_inv)
    align = _mat_mul(prop_rest, _mat_invert(prop_at_solve))
    hand_at_contact = _mat_mul(align, hand_at_solve)

    # Lift: translate hand (+prop) up in world Y.
    lift = 0.055
    hand_lifted = hand_at_contact[:]
    hand_lifted[13] = hand_at_contact[13] + lift  # column-major ty

    # Rotate about world Y through prop while linked.
    rot_yaw = math.radians(55)

    def yaw_mat(yaw, pivot):
        c, s = math.cos(yaw), math.sin(yaw)
        r = [
            c, 0, -s, 0,
            0, 1, 0, 0,
            s, 0, c, 0,
            0, 0, 0, 1,
        ]
        # T = T_pivot * R * T_-pivot applied to hand: hand' = T_pivot * R * T_-pivot * hand
        tp = [
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            pivot[0], pivot[1], pivot[2], 1,
        ]
        tm = [
            1, 0, 0, 0,
            0, 1, 0, 0,
            0, 0, 1, 0,
            -pivot[0], -pivot[1], -pivot[2], 1,
        ]
        return _mat_mul(tp, _mat_mul(r, tm))

    place_offset = (0.04, 0.0, 0.02)
    prop_place = _mat_from_trs(
        [place_offset[0], place_offset[1], place_offset[2]],
        [0.0, 0.0, 0.0, 1.0],
        [1, 1, 1],
    )
    hand_at_place = _mat_mul(prop_place, t_oih_inv)

    # Approach: start further back, move toward contact during the phase
    # (static approach was PH-REV-2316 / issue #8 RED).
    hand_approach_start = hand_at_contact[:]
    hand_approach_end = hand_at_contact[:]
    if approach_away_radial:
        rx, rz = float(hand_at_contact[12]), float(hand_at_contact[14])
        rn = math.hypot(rx, rz) or 1.0
        ux, uz = rx / rn, rz / rn
        hand_approach_start[12] = hand_at_contact[12] + 0.085 * ux
        hand_approach_start[13] = hand_at_contact[13] + 0.015
        hand_approach_start[14] = hand_at_contact[14] + 0.085 * uz
        hand_approach_end[12] = hand_at_contact[12] + 0.030 * ux
        hand_approach_end[13] = hand_at_contact[13] + 0.006
        hand_approach_end[14] = hand_at_contact[14] + 0.030 * uz
    else:
        hand_approach_start[14] = hand_at_contact[14] + 0.10  # tz further
        hand_approach_end[14] = hand_at_contact[14] + 0.04

    frames: list[dict] = []
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        phase, local = _phase_at(t)
        linked = phase in ("hold", "lift", "rotate", "place")
        # Bone close amount
        if phase == "approach":
            t_hold = 0.0
            hand_world = _mat_lerp_rigid(hand_approach_start, hand_approach_end, local)
            prop_world = prop_rest
            linked = False
        elif phase == "close":
            t_hold = local
            hand_world = _mat_lerp_rigid(hand_approach_end, hand_at_contact, local)
            # Keep prop at rest until linked at end of close
            if local >= 0.95:
                linked = True
                prop_world = _mat_mul(hand_world, t_oih)
            else:
                linked = False
                prop_world = prop_rest
        elif phase == "hold":
            t_hold = 1.0
            hand_world = hand_at_contact
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "lift":
            t_hold = 1.0
            hand_world = _mat_lerp_rigid(hand_at_contact, hand_lifted, local)
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "rotate":
            t_hold = 1.0
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw * local, pivot)
            hand_world = _mat_mul(R, hand_lifted)
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "place":
            t_hold = 1.0
            # Rigid TRS from rotated-lifted toward place (not element-wise matrix lerp).
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw, pivot)
            hand_from = _mat_mul(R, hand_lifted)
            hand_world = _mat_lerp_rigid(hand_from, hand_at_place, local)
            prop_world = _mat_mul(hand_world, t_oih)
        else:  # release
            t_hold = 1.0 - local
            hand_release = hand_at_place[:]
            if approach_away_radial:
                px = float(hand_at_place[12] - prop_place[12])
                pz = float(hand_at_place[14] - prop_place[14])
                pn = math.hypot(px, pz) or 1.0
                hand_release[12] = hand_at_place[12] + 0.075 * (px / pn)
                hand_release[13] = hand_at_place[13] + 0.015
                hand_release[14] = hand_at_place[14] + 0.075 * (pz / pn)
            else:
                hand_release[14] = hand_at_place[14] + 0.05
            hand_world = _mat_lerp_rigid(hand_at_place, hand_release, local)
            prop_world = prop_place
            linked = False

        bones = blend_bones(pose, t_hold=t_hold)
        frames.append({
            "i": i,
            "phase": phase,
            "t": t,
            "t_sec": i / float(fps),
            "linked": linked,
            "bones": bones,
            "hand_world": hand_world,
            "prop_world": prop_world,
            "handBone": grip.hand_bone,
        })
    return frames


def validate_prop_grip_compatibility(
    grip_profile: dict,
    prop_manifest: dict,
    *,
    tol_mm: float = 2.0,
) -> dict:
    """Fail-closed check verifying a prop's cylindrical grip zone matches a measured hand pose.

    Never scales the hand or prop and never falls back silently to legacy fixtures.
    """
    grip_d_raw = grip_profile.get("chosen_d_mm")
    if grip_d_raw is None:
        grip_d_raw = grip_profile.get("inscribed_diameter_mm")
    if grip_d_raw is None:
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            "grip profile missing inscribed_diameter_mm / chosen_d_mm",
            stage="procedural.handhold_grip",
        )
    grip_d = float(grip_d_raw)
    if grip_d <= 0.0:
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            f"invalid grip diameter_mm: {grip_d}",
            stage="procedural.handhold_grip",
        )

    zone = prop_manifest.get("grip_zone")
    if not isinstance(zone, dict):
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            f"prop manifest missing grip_zone: {prop_manifest.get('asset_id', '<unknown>')}",
            stage="procedural.handhold_grip",
        )
    if zone.get("shape") != "cylinder":
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            f"unsupported prop grip_zone shape: {zone.get('shape')}",
            stage="procedural.handhold_grip",
        )
    prop_d = float(zone.get("diameter_mm") or 0.0)
    if prop_d <= 0.0:
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            f"invalid prop grip_zone diameter_mm: {prop_d}",
            stage="procedural.handhold_grip",
        )
    delta_mm = abs(prop_d - grip_d)
    if delta_mm > float(tol_mm):
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            (
                f"prop grip_zone diameter {prop_d:.2f} mm differs from grip "
                f"{grip_d:.2f} mm by {delta_mm:.2f} mm (> {tol_mm:.2f} mm tol)"
            ),
            stage="procedural.handhold_grip",
            details={
                "prop_diameter_mm": prop_d,
                "grip_diameter_mm": grip_d,
                "delta_mm": round(delta_mm, 3),
                "tol_mm": float(tol_mm),
            },
        )
    return {
        "compatible": True,
        "grip_diameter_mm": grip_d,
        "prop_diameter_mm": prop_d,
        "delta_mm": round(delta_mm, 3),
        "tol_mm": float(tol_mm),
        "asset_id": prop_manifest.get("asset_id"),
    }


def load_grip_first_bundle(
    bundle_dir: Path,
    *,
    side: str = "right",
    prop_asset: str = "medicine_bottle_cup_retarget",
    tol_mm: float = 2.0,
) -> dict:
    """Load and verify a G02c/d grip-first candidate bundle (pose + prop + grip check)."""
    bundle_dir = Path(bundle_dir)
    if side not in ("left", "right"):
        raise StoryPipeError("HANDHOLD_SIDE_INVALID", f"side={side}", stage="procedural.handhold_grip")

    pose_p = bundle_dir / "poses" / f"webxr-{side}-cup-retarget.pose.json"
    grip_p = bundle_dir / "grip" / f"grip_measure_{side}_Cup.json"
    prop_p = bundle_dir / "props" / f"{prop_asset}.glb"
    prop_manifest_p = bundle_dir / "props" / f"{prop_asset}_manifest.json"
    for label, p in (
        ("pose", pose_p),
        ("grip_measure", grip_p),
        ("prop_glb", prop_p),
        ("prop_manifest", prop_manifest_p),
    ):
        if not p.is_file():
            raise StoryPipeError(
                "GRIP_BUNDLE_MISSING",
                f"missing {label}: {p}",
                stage="procedural.handhold_grip",
            )

    pose = json.loads(pose_p.read_text(encoding="utf-8"))
    errs = validate_pose(pose, require_stable=False)
    if pose.get("handedness") != side:
        errs.append(f"pose handedness {pose.get('handedness')} != {side}")
    if errs:
        raise StoryPipeError(
            "HANDHOLD_POSE_INVALID",
            "; ".join(errs),
            stage="procedural.handhold_grip",
            details={"errors": errs},
        )

    grip_profile = json.loads(grip_p.read_text(encoding="utf-8"))
    prop_manifest = json.loads(prop_manifest_p.read_text(encoding="utf-8"))
    expected_sha = prop_manifest.get("sha256")
    actual_sha = _sha256(prop_p)
    if expected_sha and expected_sha != actual_sha:
        raise StoryPipeError(
            "GRIP_BUNDLE_SHA_MISMATCH",
            f"prop sha256 mismatch for {prop_p.name}: {actual_sha} != {expected_sha}",
            stage="procedural.handhold_grip",
        )
    compat = validate_prop_grip_compatibility(grip_profile, prop_manifest, tol_mm=tol_mm)
    return {
        "side": side,
        "pose": pose,
        "pose_path": pose_p,
        "pose_sha256": _sha256(pose_p),
        "prop_path": prop_p,
        "prop_sha256": actual_sha,
        "prop_manifest": prop_manifest,
        "grip_profile": grip_profile,
        "compatibility": compat,
    }
