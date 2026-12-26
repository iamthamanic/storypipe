"""Grip-first Three.js clip export."""
from __future__ import annotations

import json
from ..handhold_grip import ValidatedGrip, _DEFAULT_ASSETS as DEFAULT_ASSETS_DIR, _sha256, load_grip_first_bundle, sample_skinned_clip
from ..scene import AXIS, SCENE_SCHEMA
from .calibration import JOB_SCHEMA
from pathlib import Path


def export_grip_first_clip_json(
    bundle_dir: Path,
    *,
    out_path: Path,
    side: str = "right",
    prop_asset: str = "medicine_bottle_cup_retarget",
    n_frames: int = 48,
    fps: int = 24,
    assets_dir: Path | None = None,
) -> dict:
    """Export a 7-phase skinned-GLB Three.js job from a validated G02c/d grip-first bundle."""
    bundle = load_grip_first_bundle(bundle_dir, side=side, prop_asset=prop_asset)
    adir = Path(assets_dir) if assets_dir else DEFAULT_ASSETS_DIR
    hand_glb = adir / f"webxr-{side}.glb"
    if not hand_glb.is_file():
        raise FileNotFoundError(f"missing hand glb: {hand_glb}")

    vg = ValidatedGrip(
        pose=bundle["pose"],
        pose_path=bundle["pose_path"],
        hand_glb=hand_glb,
        prop_glb=bundle["prop_path"],
        hand_sha256=_sha256(hand_glb),
        prop_sha256=bundle["prop_sha256"],
        pose_sha256=bundle["pose_sha256"],
        handedness=side,
        hand_bone=str(bundle["pose"]["handBone"]),
        stable=bool(bundle["pose"].get("stable", False)),
    )
    frames = sample_skinned_clip(vg, n_frames=n_frames, fps=fps, approach_away_radial=True)
    pm = bundle["prop_manifest"]
    table_y = float(pm["local_y_min_m"])

    look_x = 0.04 if side == "right" else -0.04
    side_az = -90 if side == "right" else 90
    q34_az = 40 if side == "right" else -40

    doc = {
        "schema": JOB_SCHEMA,
        "renderer": "skinned_glb",
        "fps": fps,
        "scene": {
            "table_y": table_y,
            "axis": AXIS,
        },
        "axis": AXIS,
        "scene_schema": SCENE_SCHEMA,
        "camera": {
            "kind": "ortho",
            "ortho_half_w": 0.25,
            "ortho_half_h": 0.25,
            "near": 0.01,
            "far": 4.0,
            "fixed_look_at": [look_x, 0.045, 0.0],
        },
        "views": {
            "front": {"azimuth_deg": 0, "elevation_deg": 10, "distance_m": 0.52},
            "side": {"azimuth_deg": side_az, "elevation_deg": 10, "distance_m": 0.52},
            "q34": {"azimuth_deg": q34_az, "elevation_deg": 12, "distance_m": 0.52},
        },
        "materials": {
            "profile": "katulu_flat_toon",
            "fill": "#aab494",
            "stroke": "#302c32",
            "stroke_width_px": 2.5,
            "bottle_body": "#c98e4d",
            "bottle_cap": "#ede5d7",
            "bottle_label": "#f3eddf",
            "bottle_cross": "#ab4545",
            "sleeve": "#556e76",
            "forearm": True,
        },
        "assets": {
            "hand_glb": hand_glb.name,
            "prop_glb": vg.prop_glb.name,
            "pose_json": vg.pose_path.name,
            "sha256": {
                "hand": vg.hand_sha256,
                "prop": vg.prop_sha256,
                "pose": vg.pose_sha256,
            },
            "webxr_profile": "generic-hand",
        },
        "grip": {
            "format": vg.pose.get("format"),
            "version": vg.pose.get("version"),
            "handedness": vg.handedness,
            "handBone": vg.hand_bone,
            "stable": vg.stable,
            "objectInHandBone": vg.pose.get("objectInHandBone"),
            "objectAtRest": vg.pose.get("objectAtRest"),
            "bones": vg.pose.get("bones"),
        },
        "prop": {
            "id": pm.get("asset_id", prop_asset),
            "diameter_mm": pm.get("body_diameter_mm"),
            "local_y_min_m": table_y,
            "units": "m",
            "mesh": "glb",
            "allow_parametric": False,
        },
        "frames": frames,
        "notes": {
            "double_solver": False,
            "python_grasp_overwrite": False,
            "grip_first_reuse_bundle": True,
            "transform_invariant": "T_world_prop = T_world_handBone @ T_handBone_prop",
        },
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc
