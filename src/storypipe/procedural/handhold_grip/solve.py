"""Grip pose validation, loading, rigid solve, and bone blending."""
from __future__ import annotations

import math
import os
import subprocess
from .math_types import POSE_FORMAT, POSE_VERSION, _DEFAULT_ASSETS, _sha256

import json
from pathlib import Path

from ...errors import StoryPipeError
from .math_types import ValidatedGrip, _quat_slerp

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


# Finger chains open first on release (ring/pinky lead) before wrist withdraws.
_RELEASE_OPEN_ORDER: tuple[tuple[str, float], ...] = (
    ("ring-finger", 0.0),
    ("pinky-finger", 0.05),
    ("index-finger", 0.10),
    ("middle-finger", 0.14),
    ("thumb", 0.55),
)


def blend_bones_staggered_release(pose: dict, *, open_progress: float) -> list[dict]:
    """Blend hold→rest with per-digit lead times. ``open_progress`` in [0,1]."""
    u = max(0.0, min(1.0, float(open_progress)))
    out: list[dict] = []
    for b in pose.get("bones") or []:
        name = str(b["name"])
        delay = 0.0
        for prefix, d in _RELEASE_OPEN_ORDER:
            if name.startswith(prefix):
                delay = d
                break
        span = max(1e-9, 1.0 - delay)
        t = max(0.0, min(1.0, (u - delay) / span))
        t_hold = 1.0 - t
        rest = tuple(b.get("restQuaternion") or b["quaternion"])
        hold = tuple(b["quaternion"])
        q = _quat_slerp(rest, hold, t_hold)
        entry: dict = {
            "name": b["name"],
            "quaternion": list(q),
            "restQuaternion": list(rest),
        }
        if "position" in b and b["position"] is not None:
            hold_pos = [float(x) for x in b["position"]]
            if "restPosition" in b and b["restPosition"] is not None:
                rp = [float(x) for x in b["restPosition"]]
                entry["position"] = [rp[i] + (hold_pos[i] - rp[i]) * t_hold for i in range(3)]
                entry["restPosition"] = rp
                entry["position_blend"] = 1.0
            else:
                entry["position"] = hold_pos
                entry["position_blend"] = t_hold
        out.append(entry)
    return out
