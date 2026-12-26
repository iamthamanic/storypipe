"""Grip-first bundle loading and prop compatibility checks."""
from __future__ import annotations

from .math_types import _sha256
from .solve import validate_pose

import json
from pathlib import Path

from ...errors import StoryPipeError

def validate_prop_grip_compatibility(
    grip_profile: dict,
    prop_manifest: dict,
    *,
    tol_mm: float = 2.0,
) -> dict:
    """Fail-closed check verifying a prop's cylindrical grip zone matches real measured hand aperture.

    Uses ``inscribed_diameter_mm`` as primary authority and rejects mismatched ``chosen_d_mm`` overrides.
    Never scales the hand or prop and never falls back silently to legacy fixtures.
    """
    inscribed_raw = grip_profile.get("inscribed_diameter_mm")
    chosen_raw = grip_profile.get("chosen_d_mm")
    if inscribed_raw is not None:
        grip_d = float(inscribed_raw)
        if chosen_raw is not None:
            chosen_d = float(chosen_raw)
            override_delta = abs(chosen_d - grip_d)
            if override_delta > float(tol_mm):
                raise StoryPipeError(
                    "GRIP_ZONE_MISMATCH",
                    (
                        f"chosen_d_mm {chosen_d:.2f} mm diverges from real measured "
                        f"inscribed_diameter_mm {grip_d:.2f} mm by {override_delta:.2f} mm "
                        f"(> {tol_mm:.2f} mm tol)"
                    ),
                    stage="procedural.handhold_grip",
                    details={
                        "inscribed_diameter_mm": grip_d,
                        "chosen_d_mm": chosen_d,
                        "delta_mm": round(override_delta, 3),
                        "tol_mm": float(tol_mm),
                    },
                )
    elif chosen_raw is not None:
        grip_d = float(chosen_raw)
    else:
        raise StoryPipeError(
            "GRIP_ZONE_MISMATCH",
            "grip profile missing inscribed_diameter_mm / chosen_d_mm",
            stage="procedural.handhold_grip",
        )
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
