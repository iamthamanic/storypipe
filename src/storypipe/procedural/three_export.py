"""Export skinned-hand Three.js jobs from a validated Handhold pose (schema 0.2).

Legacy capsule/joint export (0.1) is no longer produced for the active renderer path.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .handhold_grip import ValidatedGrip, load_validated_grip, sample_skinned_clip
from .object import KATULU_MEDICINE_BOTTLE
from .scene import AXIS, POC_CLOSEUP_CAMERA, SCENE_SCHEMA, S2_CAMERA_DOC, scene_manifest

JOB_SCHEMA = "storypipe.procedural.hand_three/0.2"


def export_clip_json(
    grasp=None,
    *,
    out_path: Path,
    n_frames: int = 48,
    props=None,
    side: str = "right",
    grip: ValidatedGrip | None = None,
    fps: int = 24,
    assets_dir: Path | None = None,
) -> dict:
    """Write a Three.js job with skinned GLB asset IDs + per-frame bone/world transforms.

    ``grasp`` is accepted for call-site compatibility but is **not** applied over
    Handhold bone quaternions (Gate 1: no double solver).
    """
    del grasp, props  # unused — Handhold pose is authoritative
    grip = grip or load_validated_grip(side=side, assets_dir=assets_dir)
    frames = sample_skinned_clip(grip, n_frames=n_frames, fps=fps)
    cam = POC_CLOSEUP_CAMERA
    bottle = KATULU_MEDICINE_BOTTLE

    # Paths relative to experimental package assets/ (served by render.mjs).
    hand_name = grip.hand_glb.name
    prop_name = grip.prop_glb.name

    doc = {
        "schema": JOB_SCHEMA,
        "renderer": "skinned_glb",
        "fps": fps,
        "scene": scene_manifest(camera=cam),
        "axis": AXIS,
        "scene_schema": SCENE_SCHEMA,
        "camera": {
            "kind": cam.kind,
            "ortho_half_w": max(float(cam.ortho_half_w), 0.12),
            "ortho_half_h": max(float(cam.ortho_half_h), 0.12),
            "near": cam.near,
            "far": cam.far,
            "eye": list(cam.eye),
            "target": list(cam.target),
            "up": list(cam.up),
            "px_per_meter": cam.px_per_meter,
            # Fixed look for the whole clip — must not track hand/bottle.
            "fixed_look_at": [0.0, 0.02, 0.0],
        },
        "views": {
            "front": {"azimuth_deg": 0, "elevation_deg": 8, "distance_m": 0.42},
            "side": {"azimuth_deg": 90, "elevation_deg": 8, "distance_m": 0.42},
            "q34": {"azimuth_deg": 40, "elevation_deg": 10, "distance_m": 0.42},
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
        },
        "assets": {
            "hand_glb": f"assets/{hand_name}",
            "prop_glb": f"assets/{prop_name}",
            "pose_json": str(grip.pose_path.name),
            "sha256": {
                "hand": grip.hand_sha256,
                "prop": grip.prop_sha256,
                "pose": grip.pose_sha256,
            },
            "handhold_commit": "270b74ee4d5c64f8e7d7ac19aea760115d3aba59",
            "webxr_profile": "generic-hand",
        },
        "grip": {
            "format": grip.pose.get("format"),
            "version": grip.pose.get("version"),
            "handedness": grip.handedness,
            "handBone": grip.hand_bone,
            "stable": grip.stable,
            "objectInHandBone": grip.pose.get("objectInHandBone"),
            "objectAtRest": grip.pose.get("objectAtRest"),
            "bones": grip.pose.get("bones"),
            "arm": grip.pose.get("arm"),
        },
        "prop": {
            "id": "medicine_bottle_calibrated",
            # Match calibrated GLB AABB (Y −0.048…+0.048 → 0.096 m). Parametric
            # fields are metadata only; the renderer loads assets.prop_glb.
            "radius": 0.023,
            "height": 0.096,
            "cap_radius": bottle.cap_radius,
            "cap_height": bottle.cap_height,
            "neck_height": 0.008,
            "units": "m",
            "mesh": "glb",
            "allow_parametric": False,
            "source": bottle.source,
        },
        "s2_camera_doc": S2_CAMERA_DOC,
        "frames": frames,
        "notes": {
            "double_solver": False,
            "python_grasp_overwrite": False,
            "transform_invariant": "T_world_prop = T_world_handBone @ T_handBone_prop",
        },
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc


def stage_assets_into(run_dir: Path, grip: ValidatedGrip) -> None:
    """Copy pinned GLBs next to the job for provenance (not private series art)."""
    dest = Path(run_dir) / "assets"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(grip.hand_glb, dest / grip.hand_glb.name)
    shutil.copy2(grip.prop_glb, dest / grip.prop_glb.name)
    shutil.copy2(grip.pose_path, dest / grip.pose_path.name)
