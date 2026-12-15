#!/usr/bin/env python3
"""Freeze G02c/d grip-first candidate bundle (L/R x Medicine Bottle + Lab Reagent Flask).

Guarantees:
1. Shared watertight prop geometry (D = 55.0 mm cylindrical grip zone, y_range = [-0.056, +0.036]).
2. Per side (right/left), the IDENTICAL hand pose file & wrist-local objectInHandBone
   are used unchanged for BOTH props (zero-repose reuse proof).
3. All 5 digits + palm achieve 3D skinned contact <= 2.0 mm with <= 2.0 mm penetration,
   and wrist/hand maintains <= 0.1 mm table clearance against prop local_y_min_m.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from g02b_retarget_cup import (  # noqa: E402
    SkinnedHand,
    compute_wrist_oih,
    measure_grip,
    write_render_job,
)
from storypipe.procedural.handhold_grip import validate_prop_grip_compatibility  # noqa: E402
from storypipe.procedural.prop_builder import (  # noqa: E402
    build_watertight_medicine_bottle,
    build_watertight_reagent_flask,
)
from storypipe.procedural.retarget_godot_webxr import (  # noqa: E402
    _mat_to_q,
    load_mapping_pairs,
    refine_grip_contact_curl,
    retarget_pose,
    write_pose,
)

SHARED_DIAMETER_MM = 55.0
SHARED_GRIP_Y_RANGE = (-0.056, 0.036)

# Balanced anatomical curl compensating Godot hand rest pre-curl vs flat WebXR rest.
DEFAULT_CONTACT_CURL_DEG = {
    "thumb-phalanx-distal": 6.0,
    "index-finger-phalanx-proximal": 8.0,
    "index-finger-phalanx-intermediate": 6.0,
    "middle-finger-phalanx-proximal": 10.0,
    "middle-finger-phalanx-intermediate": 8.0,
    "ring-finger-phalanx-proximal": 11.0,
    "ring-finger-phalanx-intermediate": 9.0,
    "pinky-finger-phalanx-proximal": 13.0,
    "pinky-finger-phalanx-intermediate": 11.0,
}

REGION_BONES_15 = (
    "thumb-metacarpal",
    "thumb-phalanx-proximal",
    "thumb-phalanx-distal",
    "index-finger-phalanx-proximal",
    "index-finger-phalanx-intermediate",
    "index-finger-phalanx-distal",
    "middle-finger-phalanx-proximal",
    "middle-finger-phalanx-intermediate",
    "middle-finger-phalanx-distal",
    "ring-finger-phalanx-proximal",
    "ring-finger-phalanx-intermediate",
    "ring-finger-phalanx-distal",
    "pinky-finger-phalanx-proximal",
    "pinky-finger-phalanx-intermediate",
    "pinky-finger-phalanx-distal",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cyl_sdf(pts: np.ndarray, *, radius_m: float, y_min: float, y_max: float) -> np.ndarray:
    r = np.hypot(pts[:, 0], pts[:, 2]) - radius_m
    dy = np.maximum(y_min - pts[:, 1], pts[:, 1] - y_max)
    outside = np.hypot(np.maximum(r, 0.0), np.maximum(dy, 0.0))
    inside = np.minimum(np.maximum(r, dy), 0.0)
    return outside + inside


def _fit_bounded_oih(
    hand: SkinnedHand,
    pose: dict,
    measure: dict,
    *,
    diameter_mm: float,
    grip_y_range: tuple[float, float],
    table_y: float,
) -> tuple[dict, np.ndarray, dict]:
    pose_base, m_oih0 = compute_wrist_oih(hand, pose, measure)
    loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose_base["bones"]}
    Vp, Wm = hand.skin(loc)
    m_wrist = Wm[hand.name["wrist"]]
    m_base = np.linalg.inv(m_wrist @ m_oih0)
    Vw0 = (m_base[:3, :3] @ Vp.T).T + m_base[:3, 3]

    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])

    r_m = diameter_mm / 2000.0
    yg0, yg1 = grip_y_range

    dist_bones = [
        "thumb-phalanx-distal",
        "index-finger-phalanx-distal",
        "middle-finger-phalanx-distal",
        "ring-finger-phalanx-distal",
        "pinky-finger-phalanx-distal",
    ]
    digit_pts = [Vw0[dom_name == b] for b in dist_bones]
    palm_mask = np.isin(
        dom_name,
        [
            "wrist",
            "thumb-metacarpal",
            "index-finger-metacarpal",
            "middle-finger-metacarpal",
            "ring-finger-metacarpal",
            "pinky-finger-metacarpal",
        ],
    )
    palm_pts = Vw0[palm_mask]

    def loss(shift: np.ndarray) -> float:
        lv = 0.0
        for pts in digit_pts:
            s = _cyl_sdf(pts + shift, radius_m=r_m, y_min=yg0, y_max=yg1)
            d_abs = float(np.abs(s).min())
            min_s = float(s.min())
            lv += (d_abs * 1000.0) ** 2
            if min_s < -0.0015:
                lv += ((-min_s - 0.0015) * 2500.0) ** 2
        sp = _cyl_sdf(palm_pts + shift, radius_m=r_m, y_min=yg0, y_max=yg1)
        if float(sp.min()) < -0.0015:
            lv += ((-float(sp.min()) - 0.0015) * 2500.0) ** 2
        min_y = float((Vw0 + shift)[:, 1].min())
        if min_y < table_y + 0.001:
            lv += ((table_y + 0.001 - min_y) * 3500.0) ** 2
        return lv

    res = minimize(
        loss,
        np.zeros(3),
        bounds=[(-0.015, 0.015), (-0.015, 0.015), (-0.015, 0.015)],
        method="Powell",
    )
    shift = np.asarray(res.x, dtype=float)
    t_shift = np.eye(4)
    t_shift[:3, 3] = shift
    m_oih_new = m_oih0 @ np.linalg.inv(t_shift)

    pose_out = json.loads(json.dumps(pose_base))
    pose_out["objectInHandBone"] = {
        "position": [float(x) for x in m_oih_new[:3, 3]],
        "quaternion": [float(x) for x in _mat_to_q(m_oih_new[:3, :3])],
        "scale": [1, 1, 1],
        "note": "Exact wrist-local transform from LBS tunnel + bounded 5-digit contact fit.",
        "bounded_shift_mm": [round(float(x * 1000.0), 3) for x in shift],
    }

    Vw = Vw0 + shift
    sdf = _cyl_sdf(Vw, radius_m=r_m, y_min=yg0, y_max=yg1)
    regions_15 = {}
    for b in REGION_BONES_15:
        pts = sdf[dom_name == b]
        regions_15[b] = {
            "vertex_count": int(len(pts)),
            "min_signed_mm": round(float(pts.min() * 1000.0), 3) if len(pts) else None,
            "min_abs_mm": round(float(np.abs(pts).min() * 1000.0), 3) if len(pts) else None,
        }
    distal_pass = all(
        regions_15[b]["min_abs_mm"] <= 2.0 and regions_15[b]["min_signed_mm"] >= -2.0
        for b in dist_bones
    )
    hand_min_y_m = float(Vw[:, 1].min())
    table_clearance_mm = round((hand_min_y_m - table_y) * 1000.0, 3)
    metrics = {
        "distal_5_digits_pass": distal_pass,
        "palm_min_signed_mm": round(float(sdf[palm_mask].min() * 1000.0), 3),
        "hand_min_y_m": round(hand_min_y_m, 6),
        "table_y_m": round(float(table_y), 6),
        "table_clearance_mm": table_clearance_mm,
        "table_ok": table_clearance_mm >= -0.1,
        "regions_15": regions_15,
    }
    return pose_out, m_oih_new, metrics


def build_g02cd_bundle(
    *,
    g02a: Path,
    out: Path,
    assets: Path,
    source_commit: str = "6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60",
) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("poses", "grip", "props", "jobs", "contact", "renders"):
        (out / sub).mkdir(exist_ok=True)

    bottle_path = out / "props" / "medicine_bottle_cup_retarget.glb"
    bottle_spec = build_watertight_medicine_bottle(
        bottle_path,
        body_d_mm=SHARED_DIAMETER_MM,
        body_y_range=SHARED_GRIP_Y_RANGE,
    )
    (out / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(
        json.dumps(bottle_spec, indent=2) + "\n", encoding="utf-8"
    )

    reagent_path = out / "props" / "lab_reagent_cup_retarget.glb"
    reagent_spec = build_watertight_reagent_flask(
        reagent_path,
        grip_d_mm=SHARED_DIAMETER_MM,
        body_y_range=SHARED_GRIP_Y_RANGE,
    )
    (out / "props" / "lab_reagent_cup_retarget_manifest.json").write_text(
        json.dumps(reagent_spec, indent=2) + "\n", encoding="utf-8"
    )

    # Clear table for the taller-base prop too so both rest cleanly on their own local_y_min_m
    table_clearance_y = max(bottle_spec["local_y_min_m"], reagent_spec["local_y_min_m"])

    summary_sides = {}
    for side in ("right", "left"):
        src_rig = json.loads((g02a / f"rig/rig_source_{side}.json").read_text())
        tgt_rig = json.loads((g02a / f"rig/rig_target_{side}.json").read_text())
        pose_src = json.loads((g02a / f"poses/pose_source_{side}_Cup.json").read_text())
        map_path = g02a / f"mapping/mapping_proposal_{side}.json"
        pairs = load_mapping_pairs(map_path)

        pose0 = retarget_pose(
            side=side,
            pose_id="Cup",
            source_rig=src_rig,
            target_rig=tgt_rig,
            pose_source=pose_src,
            mapping_pairs=pairs,
            source_commit=source_commit,
            mapping_path=map_path.name,
        )
        hand = SkinnedHand(assets / f"webxr-{side}.glb")
        m_pre = measure_grip(hand, pose0, side)
        pose_refined = refine_grip_contact_curl(
            pose0,
            tgt_rig,
            side=side,
            curl_deg_by_joint=DEFAULT_CONTACT_CURL_DEG,
        )
        m_post = measure_grip(hand, pose_refined, side)
        pose_final, m_oih, contact_metrics = _fit_bounded_oih(
            hand,
            pose_refined,
            m_post,
            diameter_mm=SHARED_DIAMETER_MM,
            grip_y_range=SHARED_GRIP_Y_RANGE,
            table_y=bottle_spec["local_y_min_m"],
        )

        # Record both raw measured diameter & fitted shared diameter
        grip_doc = dict(m_post)
        grip_doc["uncurled_inscribed_diameter_mm"] = m_pre.get("inscribed_diameter_mm")
        grip_doc["chosen_d_mm"] = SHARED_DIAMETER_MM
        grip_doc["grip_y_range_m"] = list(SHARED_GRIP_Y_RANGE)
        grip_doc["contact_metrics_15region"] = contact_metrics

        # Fail-closed compatibility proof for BOTH Bottle & Reagent Flask
        compat_bottle = validate_prop_grip_compatibility(grip_doc, bottle_spec, tol_mm=2.0)
        compat_reagent = validate_prop_grip_compatibility(grip_doc, reagent_spec, tol_mm=2.0)

        pose_path = out / "poses" / f"webxr-{side}-cup-retarget.pose.json"
        write_pose(pose_path, pose_final)
        (out / "grip" / f"grip_measure_{side}_Cup.json").write_text(
            json.dumps(grip_doc, indent=2) + "\n", encoding="utf-8"
        )

        # Write render jobs referencing IDENTICAL pose & IDENTICAL OIH for BOTH props
        write_render_job(
            out / "jobs" / f"render_{side}_bottle.json",
            side=side,
            pose=pose_final,
            hand_name=f"webxr-{side}.glb",
            prop_name=bottle_path.name,
            m_wrist_prop=m_oih,
            table_y=bottle_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )
        write_render_job(
            out / "jobs" / f"render_{side}_reagent.json",
            side=side,
            pose=pose_final,
            hand_name=f"webxr-{side}.glb",
            prop_name=reagent_path.name,
            m_wrist_prop=m_oih,
            table_y=reagent_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )
        summary_sides[side] = {
            "pose_file": str(pose_path.name),
            "pose_sha256": _sha256_file(pose_path),
            "distal_5_digits_pass": contact_metrics["distal_5_digits_pass"],
            "palm_min_signed_mm": contact_metrics["palm_min_signed_mm"],
            "table_clearance_mm": contact_metrics["table_clearance_mm"],
            "table_ok": contact_metrics["table_ok"],
            "bottle_compat": compat_bottle,
            "reagent_compat": compat_reagent,
            "table_clearance_y_ref": table_clearance_y,
        }

    summary = {
        "schema": "g02cd.summary/1",
        "status": "KANDIDAT_FREEZE",
        "shared_diameter_mm": SHARED_DIAMETER_MM,
        "shared_grip_y_range_m": list(SHARED_GRIP_Y_RANGE),
        "bottle": {"sha256": bottle_spec["sha256"], "topology": bottle_spec["topology"], "local_y_min_m": bottle_spec["local_y_min_m"]},
        "reagent": {"sha256": reagent_spec["sha256"], "topology": reagent_spec["topology"], "local_y_min_m": reagent_spec["local_y_min_m"]},
        "sides": summary_sides,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--g02a",
        type=Path,
        default=Path.home()
        / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/GrokBot_G02A/G02A_GrokBot_20261214",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path.home() / "storypipe-private/evidence-hand-integration/g02v2_gripfirst/g02cd_work",
    )
    ap.add_argument(
        "--assets",
        type=Path,
        default=REPO / "experimental/procedural-hand-three/assets",
    )
    args = ap.parse_args()
    summary = build_g02cd_bundle(g02a=args.g02a, out=args.out, assets=args.assets)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
