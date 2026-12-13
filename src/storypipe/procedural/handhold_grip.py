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
    """Blend rest→hold bone locals. ``t_hold`` in [0,1]. Does not invent Euler angles."""
    t = max(0.0, min(1.0, float(t_hold)))
    out = []
    for b in pose.get("bones") or []:
        rest = tuple(b.get("restQuaternion") or b["quaternion"])
        hold = tuple(b["quaternion"])
        q = _quat_slerp(rest, hold, t)
        out.append({
            "name": b["name"],
            "quaternion": list(q),
            "restQuaternion": list(rest),
        })
    return out


def sample_skinned_clip(grip: ValidatedGrip, *, n_frames: int = 48, fps: int = 24) -> list[dict]:
    """Phases approach→release with stable objectInHandBone while linked.

    Transform invariant while holding:
    ``T_world_prop = T_world_handBone @ T_handBone_prop``.
    """
    from .motion import DEFAULT_PHASES, _phase_at, _smooth

    pose = grip.pose
    oih = pose["objectInHandBone"]

    # Rest prop world: upright on the table (fixture), not Handhold's tilted objectAtRest.
    # objectInHandBone stays the authoritative grip offset from the validated pose.
    prop_rest = _mat_from_trs([0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0], [1, 1, 1])
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    t_oih_inv = _mat_invert(t_oih)
    # At contact: derive hand world so prop does not jump:
    # T_hand = T_prop @ inverse(T_handBone_prop)
    hand_at_contact = _mat_mul(prop_rest, t_oih_inv)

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

    # Approach hand: back off along -Z from contact.
    hand_approach = hand_at_contact[:]
    hand_approach[14] = hand_at_contact[14] + 0.08  # tz

    frames: list[dict] = []
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        phase, local = _phase_at(t)
        linked = phase in ("hold", "lift", "rotate", "place")
        # Bone close amount
        if phase == "approach":
            t_hold = 0.0
            hand_world = hand_approach
            prop_world = prop_rest
            linked = False
        elif phase == "close":
            t_hold = local
            # lerp hand approach → contact
            hand_world = [
                hand_approach[k] + (hand_at_contact[k] - hand_approach[k]) * _smooth(local)
                for k in range(16)
            ]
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
            hand_world = [
                hand_at_contact[k] + (hand_lifted[k] - hand_at_contact[k]) * _smooth(local)
                for k in range(16)
            ]
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "rotate":
            t_hold = 1.0
            pivot = (
                hand_lifted[12] + t_oih[12],  # approx — use prop center from composed
                hand_lifted[13] + t_oih[13],
                hand_lifted[14] + t_oih[14],
            )
            # Better pivot: prop world translation at lift start
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw * _smooth(local), pivot)
            hand_world = _mat_mul(R, hand_lifted)
            prop_world = _mat_mul(hand_world, t_oih)
        elif phase == "place":
            t_hold = 1.0
            # from rotated-lifted toward place
            prop0 = _mat_mul(hand_lifted, t_oih)
            pivot = (prop0[12], prop0[13], prop0[14])
            R = yaw_mat(rot_yaw, pivot)
            hand_from = _mat_mul(R, hand_lifted)
            hand_world = [
                hand_from[k] + (hand_at_place[k] - hand_from[k]) * _smooth(local)
                for k in range(16)
            ]
            prop_world = _mat_mul(hand_world, t_oih)
        else:  # release
            t_hold = 1.0 - local
            hand_world = hand_at_place[:]
            hand_world[14] = hand_at_place[14] + 0.05 * _smooth(local)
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
