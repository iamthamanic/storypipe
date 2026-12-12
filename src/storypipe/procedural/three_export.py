"""Export shared-scene pose frames for the private Three.js skinned-hand PoC.

Writes JSON only — no WebGL in the engine. The private renderer under
``~/storypipe-private/procedural-hand-three/`` consumes this contract and renders
hand + bottle together with true depth (P1/P3). Same CRS as ``scene.py``.
"""
from __future__ import annotations

import json
from pathlib import Path

from .grasp import GraspCandidate, grasp_to_dict
from .hand import HandProportions, build_bones, fk
from .motion import sample_clip
from .object import KATULU_MEDICINE_BOTTLE
from .scene import (
    AXIS,
    POC_CLOSEUP_CAMERA,
    SCENE_SCHEMA,
    S2_CAMERA_DOC,
    scene_manifest,
)


def _joints_payload(joints) -> list[dict]:
    return [
        {
            "name": j.name,
            "origin": list(j.origin),
            "tip": list(j.tip),
            "radius": j.radius,
        }
        for j in joints
    ]


def export_clip_json(
    grasp: GraspCandidate,
    *,
    out_path: Path,
    n_frames: int = 48,
    props: HandProportions | None = None,
    side: str = "right",
) -> dict:
    """Write a Three.js job: shared camera + per-frame wrist/pose/joints/bottle."""
    props = props or HandProportions.katulu_rig2()
    bones = build_bones(props, side=side)
    clip = sample_clip(grasp, n_frames=n_frames)
    frames = []
    for i, st in enumerate(clip):
        joints = fk(
            bones, st.pose, props,
            wrist_xyz=st.wrist_xyz,
            wrist_yaw=st.wrist_yaw,
            wrist_pitch=st.wrist_pitch,
            wrist_roll=st.wrist_roll,
        )
        bottle = {
            "center": list(st.bottle_xyz),
            "yaw": float(st.bottle_yaw),
            "radius": KATULU_MEDICINE_BOTTLE.radius,
            "height": KATULU_MEDICINE_BOTTLE.height,
            "cap_radius": KATULU_MEDICINE_BOTTLE.cap_radius,
            "cap_height": KATULU_MEDICINE_BOTTLE.cap_height,
        }
        frames.append({
            "i": i,
            "phase": st.phase,
            "wrist_xyz": list(st.wrist_xyz),
            "wrist_yaw": st.wrist_yaw,
            "wrist_pitch": st.wrist_pitch,
            "wrist_roll": st.wrist_roll,
            "pose": st.pose,
            "joints": _joints_payload(joints),
            "bottle": bottle,
        })
    cam = POC_CLOSEUP_CAMERA
    doc = {
        "schema": "storypipe.procedural.hand_three/0.1",
        "scene": scene_manifest(camera=cam),
        "axis": AXIS,
        "scene_schema": SCENE_SCHEMA,
        "camera": {
            "kind": cam.kind,
            "ortho_half_w": cam.ortho_half_w,
            "ortho_half_h": cam.ortho_half_h,
            "near": cam.near,
            "far": cam.far,
            "eye": list(cam.eye),
            "target": list(cam.target),
            "up": list(cam.up),
            "px_per_meter": cam.px_per_meter,
        },
        "views": {
            "front": {"azimuth_deg": 0, "elevation_deg": 0},
            "side": {"azimuth_deg": 90, "elevation_deg": 0},
            "q34": {"azimuth_deg": 40, "elevation_deg": 8},
        },
        "materials": {
            "profile": "katulu_flat_toon",
            "fill": "#a8b78f",
            "stroke": "#302c32",
            "stroke_width_px": 2.5,
            # Match series medicine_bottle.svg tokens (amber body, cream cap/label, red cross).
            "bottle_body": "#c98e4d",
            "bottle_cap": "#ede5d7",
            "bottle_label": "#f3eddf",
            "bottle_cross": "#ab4545",
        },
        "proportions": props.source,
        "grasp": grasp_to_dict(grasp),
        "s2_camera_doc": S2_CAMERA_DOC,
        "frames": frames,
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return doc
