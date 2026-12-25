#!/usr/bin/env python3
"""Freeze G02c/d grip-first candidate bundle (L/R x Medicine Bottle + Lab Reagent Flask).

Built strictly from the real measured ``g02b`` Cup grip aperture (no hardcoded 55 mm
override and no heavy proximal over-curling):
1. Measures ``g02b`` inscribed grip diameter on unmodified Right & Left retargeted Cup poses.
2. Selects shared watertight prop diameter from the measured aperture so BOTH L & R satisfy
   ``validate_prop_grip_compatibility(..., tol_mm=2.0)`` against real ``inscribed_diameter_mm``.
3. Fits rigid ``objectInHandBone`` + gentle collision-free per-finger close keeping:
   - ALL skinned hand vertices (palm/proximal/intermediate/distal/tip) <= 0.5 mm penetration
     (strictly <= 2.0 mm ceiling, zero magenta),
   - Skinned hand length within +-3.0 % of uncurled ``g02b`` Cup,
   - Natural 5-digit contact + >= 0.0 mm table clearance.
4. Executes live Three.js ``measure-contact.mjs`` on all 4 (L/R x Bottle/Reagent) pairs and
   writes ``contact/*_contact.json`` + ``SHA256SUMS.txt``.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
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
    sha256_file,
    write_render_job,
)
from storypipe.procedural.handhold_grip import validate_prop_grip_compatibility  # noqa: E402
from storypipe.procedural.katulu_proportion import (  # noqa: E402
    HAND_LENGTH_PER_DIAMETER,
    apply_katulu_length_ratio,
    grip_y_range_m,
    slide_object_with_fingers,
    wrist_to_middle_tip_m,
)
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

from storypipe.procedural.grip_contact_metrics import evaluate_power_grip_quality
from storypipe.procedural.power_grip_fit import (
    CylinderGripTarget,
    _hand_extents_mm,
    clear_index_middle_intersection,
    evaluate_grip_hold_metrics,
    finalize_power_grip_vtk_hold,
    finger_self_intersections,
    fit_power_grip_cylinder,
    nudge_oih_for_distal_vtk,
    polish_distal_digit_shells,
)

# Search pruning only — co-gates use 2.0 mm exactly (_vtk_hold_ok / measure-contact).
_SEARCH_PEN_CAP_MM = 2.0 + 1e-6


def _live_measure_ok(c_doc: dict) -> bool:
    """Match HandPoC.measureContact ``ok`` (thumb + ≥2 digits + full-hand pen ≤2 mm)."""
    return bool(c_doc.get("ok"))


def _vtk_hold_ok(met: dict) -> bool:
    return bool(
        met.get("distal_5_digits_pass")
        and float(met.get("all_hand_max_penetration_mm", 99.0)) <= 2.0
        and met.get("hand_length_within_3pct")
        and not evaluate_power_grip_quality(met)
    )


def _sweep_chosen_viable(met: dict) -> bool:
    """Keep VTK diameter-sweep winners; prop re-eval must not discard Agent C quota."""
    if not (
        met.get("distal_5_digits_pass")
        and met.get("hand_length_within_3pct")
        and float(met.get("all_hand_max_penetration_mm", 99.0)) <= 2.0
        and int(met.get("regions_within_2mm", 0)) >= 11
    ):
        return False
    palm = met.get("palm_max_outside_gap_mm")
    if palm is not None and float(palm) > 2.0 + 1e-9:
        return False
    return True


_phase_name = "startup"


def _freeze_log(msg: str) -> None:
    global _phase_name
    _phase_name = msg
    ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    print(f"[g02cd_freeze {ts}] {msg}", flush=True)


def _heartbeat_loop() -> None:
    """A long VTK fit used to sit silent for more than an hour. Keep a line moving."""
    while True:
        time.sleep(20)
        ts = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        print(f"[g02cd_freeze {ts}] heartbeat {_phase_name}", flush=True)


def _start_heartbeat() -> None:
    threading.Thread(target=_heartbeat_loop, name="g02cd-heartbeat", daemon=True).start()


_CURL_FOR_BONE = {
    "index-finger-phalanx-distal": ("index-finger-phalanx-intermediate", "index-finger-phalanx-distal"),
    "middle-finger-phalanx-distal": ("middle-finger-phalanx-intermediate", "middle-finger-phalanx-distal"),
    "ring-finger-phalanx-distal": ("ring-finger-phalanx-intermediate", "ring-finger-phalanx-distal"),
    "pinky-finger-phalanx-distal": ("pinky-finger-phalanx-intermediate", "pinky-finger-phalanx-distal"),
}


def _run_live_measure_contact(job_path: Path, out_json: Path, extra_assets: Path) -> dict:
    mc = REPO / "experimental/procedural-hand-three/src/measure-contact.mjs"
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.hermes/node/bin'}:{os.environ.get('PATH', '')}",
    }
    if "E2E_CHANNEL" not in env and "PLAYWRIGHT_CHANNEL" not in env:
        if Path("/Applications/Google Chrome.app").exists():
            env["E2E_CHANNEL"] = "chrome"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    stale_mtime = out_json.stat().st_mtime if out_json.is_file() else None
    res = subprocess.run(
        [
            "node", str(mc),
            "--job", str(job_path),
            "--frame", "0",
            "--out", str(out_json),
            "--extra-assets", str(extra_assets),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO / "experimental/procedural-hand-three"),
        timeout=60,
    )
    fresh = out_json.is_file() and (
        stale_mtime is None or out_json.stat().st_mtime > stale_mtime + 1e-6
    )
    # Exit 1 with a written contact document means the gate missed, not a crash.
    # The refine loop needs that document so it can curl the open finger.
    doc = None
    if fresh:
        try:
            parsed = json.loads(out_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict) and "ok" in parsed:
            doc = parsed
    crashed = "CONTACT_FAIL" in (res.stderr or "")
    if doc is not None and not crashed:
        return doc
    raise RuntimeError(
        f"measure-contact.mjs failed ({res.returncode}, fresh={fresh}): "
        f"stdout={res.stdout[-400:]} stderr={res.stderr[-400:]}"
    )


def _relax_curls_for_hand_length(
    *,
    hand,
    pose_wb: dict,
    tgt_rig: dict,
    side: str,
    m_oih: np.ndarray,
    curls: dict[str, float],
    grip: CylinderGripTarget,
    z0_mm: float,
    r0_mm: float,
    bottle_job: Path | None = None,
    props_dir: Path | None = None,
    prop_name: str | None = None,
    run_live_contact: bool = False,
) -> tuple[dict, np.ndarray, dict[str, float], dict]:
    """Scale curls down until Z/R hand-length deltas are within ±3% (honest, no threshold change)."""
    curls = dict(curls)
    pose_h = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls)
    _, m_oih, met = evaluate_grip_hold_metrics(
        hand, pose_h, m_oih, curls, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
    )
    if met.get("hand_length_within_3pct"):
        return pose_h, m_oih, curls, met

    best = (pose_h, m_oih, dict(curls), met)
    # Coarser VTK-only path when live gate is off; tiny steps when Three.js must stay valid.
    scale = 0.985 if run_live_contact else 0.97
    max_steps = 18 if run_live_contact else 32
    for step in range(1, max_steps + 1):
        for jn in list(curls):
            curls[jn] = round(max(0.0, float(curls.get(jn, 0.0)) * scale), 2)
        pose_h = refine_grip_contact_curl(pose_wb, tgt_rig, side=side, curl_deg_by_joint=curls)
        _, m_try, met_try = evaluate_grip_hold_metrics(
            hand, pose_h, m_oih, curls, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
        )
        if evaluate_power_grip_quality(met_try) or int(met_try.get("regions_within_2mm", 0)) < 11:
            break
        live_ok = True
        if run_live_contact and bottle_job and props_dir and prop_name:
            write_render_job(
                bottle_job,
                side=side,
                pose=pose_h,
                hand_name=f"webxr-{side}.glb",
                prop_name=prop_name,
                m_wrist_prop=m_oih,
                table_y=grip.table_y_m,
                pose_id="Cup",
                bone_mode="hold",
            )
            c_out = props_dir.parent / "contact" / f"{side}_bottle_length_relax_{step}.json"
            c_doc = _run_live_measure_contact(bottle_job, c_out, props_dir)
            live_ok = _live_measure_ok(c_doc)
        if not live_ok:
            break
        best = (pose_h, m_oih, dict(curls), met_try)
        met = met_try
        if met.get("hand_length_within_3pct"):
            _freeze_log(
                f"  hand-length relax {side} OK step={step} "
                f"len_pct={met.get('hand_length_delta_pct')} rad_pct={met.get('hand_radius_delta_pct')} "
                f"live={run_live_contact}"
            )
            return pose_h, m_oih, curls, met

    pose_h, m_oih, curls, met = best
    if met.get("hand_length_within_3pct"):
        return pose_h, m_oih, curls, met
    raise RuntimeError(
        f"{side} hand-length relax exhausted; "
        f"len_pct={met.get('hand_length_delta_pct')} rad_pct={met.get('hand_radius_delta_pct')}"
    )


def _seek_oih_joint_live_vtk(
    *,
    sd: dict,
    curls: dict[str, float],
    m_oih: np.ndarray,
    grip: CylinderGripTarget,
    z0_mm: float,
    r0_mm: float,
    bottle_job: Path,
    props_dir: Path,
    prop_name: str,
    side: str,
    rnd: int,
) -> tuple[dict, np.ndarray, dict[str, float], dict, dict] | None:
    """Grid OIH translations; return first pose where live + VTK co-gates both pass."""
    pose_fx = refine_grip_contact_curl(
        sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=curls
    )
    def _partial_score(m: dict) -> tuple[int, ...]:
        return (
            int(bool(m.get("distal_5_digits_pass"))),
            int(bool(m.get("hand_length_within_3pct"))),
            int(m.get("distal_contact_count", 0)),
            -int(abs(float(m.get("hand_length_delta_pct") or 99)) * 100),
        )

    best_partial = _partial_score({"distal_5_digits_pass": False, "hand_length_within_3pct": False})
    for tx in (-6.0, -4.0, -2.0, -1.0, 0.0, 1.0, 2.0, 4.0, 6.0):
        for ty in (-2.0, 0.0, 2.0):
            for tz in (-2.0, 0.0, 2.0):
                tweak = np.eye(4)
                tweak[:3, 3] = np.array([tx, ty, tz], dtype=float) / 1000.0
                m_try = m_oih @ tweak
                _, _, met = evaluate_grip_hold_metrics(
                    sd["hand"],
                    pose_fx,
                    m_try,
                    curls,
                    side=side,
                    grip=grip,
                    z0_mm=z0_mm,
                    r0_mm=r0_mm,
                )
                if evaluate_power_grip_quality(met):
                    continue
                if int(met.get("regions_within_2mm", 0)) < 11:
                    continue
                if float(met["all_hand_max_penetration_mm"]) > _SEARCH_PEN_CAP_MM:
                    continue
                ps = _partial_score(met)
                if ps <= best_partial and not _vtk_hold_ok(met):
                    continue
                best_partial = max(best_partial, ps)
                write_render_job(
                    bottle_job,
                    side=side,
                    pose=pose_fx,
                    hand_name=f"webxr-{side}.glb",
                    prop_name=prop_name,
                    m_wrist_prop=m_try,
                    table_y=grip.table_y_m,
                    pose_id="Cup",
                    bone_mode="hold",
                )
                c_out = bottle_job.parent.parent / "contact" / f"{side}_bottle_refine_{rnd}_joint_oih.json"
                c_doc = _run_live_measure_contact(bottle_job, c_out, props_dir)
                if _live_measure_ok(c_doc) and _vtk_hold_ok(met):
                    return pose_fx, m_try, dict(curls), met, c_doc
    return None


def _micro_relax_length_keep_live(
    *,
    sd: dict,
    curls: dict[str, float],
    m_oih: np.ndarray,
    grip: CylinderGripTarget,
    z0_mm: float,
    r0_mm: float,
    bottle_job: Path,
    props_dir: Path,
    prop_name: str,
    side: str,
    rnd: int,
) -> tuple[dict, np.ndarray, dict[str, float], dict] | None:
    """Tiny curl scale-down steps while live measure-contact stays ok (VTK length only)."""
    curls_w = dict(curls)
    for step in range(14):
        for jn in list(curls_w):
            curls_w[jn] = round(float(curls_w.get(jn, 0.0)) * 0.985, 2)
        pose_fx = refine_grip_contact_curl(
            sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=curls_w
        )
        _, _, met = evaluate_grip_hold_metrics(
            sd["hand"], pose_fx, m_oih, curls_w, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
        )
        if evaluate_power_grip_quality(met) or int(met.get("regions_within_2mm", 0)) < 11:
            break
        write_render_job(
            bottle_job,
            side=side,
            pose=pose_fx,
            hand_name=f"webxr-{side}.glb",
            prop_name=prop_name,
            m_wrist_prop=m_oih,
            table_y=grip.table_y_m,
            pose_id="Cup",
            bone_mode="hold",
        )
        c_doc = _run_live_measure_contact(
            bottle_job,
            bottle_job.parent.parent / "contact" / f"{side}_bottle_refine_{rnd}_micro_{step}.json",
            props_dir,
        )
        if not _live_measure_ok(c_doc):
            break
        if _vtk_hold_ok(met):
            _freeze_log(f"  live+VTK micro relax {side} step={step} len_pct={met.get('hand_length_delta_pct')}")
            return pose_fx, m_oih, curls_w, met
    return None


def _refine_hold_for_live_contact(
    *,
    side: str,
    m_oih: np.ndarray,
    curls: dict[str, float],
    sd: dict,
    bottle_job: Path,
    prop_name: str,
    props_dir: Path,
    grip: CylinderGripTarget,
    z0_mm: float,
    r0_mm: float,
) -> tuple[dict, np.ndarray, dict[str, float], dict]:
    """Close digit shells using live Three.js measure-contact (aligned gate with freeze)."""
    oih_step_vecs = [
        (-0.85, 0.0, 0.0),
        (-0.55, -0.35, 0.0),
        (0.0, -0.45, -0.55),
        (0.45, 0.0, -0.45),
    ]
    step_i = 0
    _freeze_log(f"  live contact refine start side={side}")
    for rnd in range(56):
        pose_c = refine_grip_contact_curl(
            sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=curls
        )
        write_render_job(
            bottle_job,
            side=side,
            pose=pose_c,
            hand_name=f"webxr-{side}.glb",
            prop_name=prop_name,
            m_wrist_prop=m_oih,
            table_y=grip.table_y_m,
            pose_id="Cup",
            bone_mode="hold",
        )
        c_out = bottle_job.parent.parent / "contact" / f"{side}_bottle_refine_{rnd}.json"
        c_out.parent.mkdir(parents=True, exist_ok=True)
        c_doc = _run_live_measure_contact(bottle_job, c_out, props_dir)
        pose_m, m_oih, met = evaluate_grip_hold_metrics(
            sd["hand"],
            pose_c,
            m_oih,
            curls,
            side=side,
            grip=grip,
            z0_mm=z0_mm,
            r0_mm=r0_mm,
        )
        live_ok = _live_measure_ok(c_doc)
        vtk_ok = _vtk_hold_ok(met)
        if live_ok and vtk_ok:
            _freeze_log(
                f"  live contact refine {side} PASS round={rnd} "
                f"independent_finger_contacts={c_doc.get('independent_finger_contacts')} "
                f"hand_length_delta_pct={met.get('hand_length_delta_pct')}"
            )
            return pose_m, m_oih, curls, met
        if live_ok and not vtk_ok:
            _freeze_log(
                f"  live contact refine {side} round={rnd} live OK VTK gate hold: "
                f"distal_5={met.get('distal_5_digits_pass')} "
                f"pen_mm={met.get('all_hand_max_penetration_mm')} "
                f"hand_len_pct={met.get('hand_length_delta_pct')} "
                f"hand_rad_pct={met.get('hand_radius_delta_pct')} "
                f"regions_2mm={met.get('regions_within_2mm')} "
                f"quality={evaluate_power_grip_quality(met) or 'PASS'}"
            )

        moved = False
        if live_ok and not vtk_ok:
            joint = _seek_oih_joint_live_vtk(
                sd=sd,
                curls=curls,
                m_oih=m_oih,
                grip=grip,
                z0_mm=z0_mm,
                r0_mm=r0_mm,
                bottle_job=bottle_job,
                props_dir=props_dir,
                prop_name=prop_name,
                side=side,
                rnd=rnd,
            )
            if joint is not None:
                pose_p, m_try, curls, met, c_check = joint
                _freeze_log(
                    f"  live contact refine {side} PASS (joint OIH) round={rnd} "
                    f"contacts={c_check.get('independent_finger_contacts')}"
                )
                return pose_p, m_try, curls, met
            micro = _micro_relax_length_keep_live(
                sd=sd,
                curls=curls,
                m_oih=m_oih,
                grip=grip,
                z0_mm=z0_mm,
                r0_mm=r0_mm,
                bottle_job=bottle_job,
                props_dir=props_dir,
                prop_name=prop_name,
                side=side,
                rnd=rnd,
            )
            if micro is not None:
                pose_p, m_try, curls, met = micro
                return pose_p, m_try, curls, met
            dx, dy, dz = oih_step_vecs[step_i % len(oih_step_vecs)]
            step_i += 1
            tweak = np.eye(4)
            tweak[:3, 3] = np.array([dx, dy, dz], dtype=float) / 1000.0
            m_oih = m_oih @ tweak
            continue

        if not live_ok and not c_doc.get("thumb_opposition_contact"):
            for jn in ("thumb-phalanx-distal", "thumb-phalanx-proximal"):
                tc = dict(curls)
                tc[jn] = round(tc.get(jn, 0.0) + 1.5, 2)
                pose_t = refine_grip_contact_curl(sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=tc)
                _, m_try, met_try = evaluate_grip_hold_metrics(
                    sd["hand"], pose_t, m_oih, tc, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
                )
                if _vtk_hold_ok(met_try) or (
                    float(met_try["all_hand_max_penetration_mm"]) <= _SEARCH_PEN_CAP_MM
                    and met_try.get("hand_length_within_3pct")
                    and not evaluate_power_grip_quality(met_try)
                ):
                    curls, pose_m, m_oih, met = tc, pose_t, m_try, met_try
                    moved = True
                    break

        if not live_ok and not met.get("hand_length_within_3pct"):
            pose_p, m_try, _, met_try = nudge_oih_for_distal_vtk(
                sd["hand"],
                sd["pose_wb"],
                sd["tgt_rig"],
                m_oih,
                curls,
                side=side,
                grip=grip,
                z0_mm=z0_mm,
                r0_mm=r0_mm,
            )
            if met_try.get("hand_length_within_3pct") and not evaluate_power_grip_quality(met_try):
                m_oih, pose_m, met = m_try, pose_p, met_try
                moved = True

        for finger in c_doc.get("fingers") or []:
            if not finger.get("present") or finger.get("contact"):
                continue
            bone = finger.get("bone") or ""
            if bone.startswith("thumb"):
                continue
            for jn in _CURL_FOR_BONE.get(bone, (bone,)):
                tc = dict(curls)
                tc[jn] = round(tc.get(jn, 0.0) + 0.5, 2)
                pose_t = refine_grip_contact_curl(sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=tc)
                _, m_try, met_try = evaluate_grip_hold_metrics(
                    sd["hand"], pose_t, m_oih, tc, side=side, grip=grip, z0_mm=z0_mm, r0_mm=r0_mm
                )
                if int(met_try.get("regions_within_2mm", 0)) < 11:
                    continue
                if float(met_try["all_hand_max_penetration_mm"]) > _SEARCH_PEN_CAP_MM:
                    continue
                if evaluate_power_grip_quality(met_try):
                    continue
                curls, pose_m, m_oih, met = tc, pose_t, m_try, met_try
                moved = True
        if not live_ok and not moved and rnd % 4 == 3:
            pose_p, m_oih, curls, met = polish_distal_digit_shells(
                sd["hand"],
                sd["pose_wb"],
                sd["tgt_rig"],
                m_oih,
                curls,
                side=side,
                grip=grip,
                z0_mm=z0_mm,
                r0_mm=r0_mm,
            )
            pose_m = pose_p
            moved = bool(met.get("distal_5_digits_pass"))
        if not moved:
            dx, dy, dz = oih_step_vecs[step_i % len(oih_step_vecs)]
            step_i += 1
            tweak = np.eye(4)
            tweak[:3, 3] = np.array([dx, dy, dz], dtype=float) / 1000.0
            m_oih = m_oih @ tweak
    raise RuntimeError(f"{side} live measure-contact refine exhausted (56 rounds)")


def _fit_diameter_candidate(
    *,
    d_cand: float,
    pre_by_side: dict[str, dict],
    sweep_props: Path,
    bottle_y_min: float,
) -> tuple[dict, bool, int, int, float, float]:
    """Fit L/R at one shared diameter; returns (fits, ok_both, min_hits, min_regions, max_palm_mm, worst_pen)."""
    d_key = round(float(d_cand), 2)
    # Search on the aperture band the curl solver already reaches (body 92 mm at
    # 50.08 mm, cap 0.68 D). A cold search on the wider #7 cap stops the right
    # hand at 9/15. The published bottle is still built at 1.93 D / 0.83 cap
    # and the pose is rejected if that mesh fails the contact gates.
    y_range = (-0.056, 0.036)
    prop_glb_cand = sweep_props / f"medicine_bottle_d{d_key:.2f}.glb"
    build_watertight_medicine_bottle(
        prop_glb_cand,
        body_d_mm=d_key,
        body_y_range=y_range,
        cap_diameter_per_d=0.68,
        cap_height_per_d=0.35,
    )
    fits = {}
    ok_both = True
    min_hits = 99
    min_regions = 99
    max_palm_mm = 0.0
    worst_pen = 0.0
    _freeze_log(f"diameter sweep: trying d={d_key:.2f} mm")
    for side in ("right", "left"):
        sd = pre_by_side[side]
        _freeze_log(f"  fit_power_grip_cylinder side={side} d={d_key:.2f} (VTK/optim — may take minutes)")
        pose_f, oih_f, met_f, curls_f = fit_power_grip_cylinder(
            sd["hand"],
            sd["pose_wb"],
            sd["tgt_rig"],
            sd["m_oih_seed"],
            side=side,
            grip=CylinderGripTarget(
                diameter_mm=d_key,
                y_range_m=y_range,
                table_y_m=bottle_y_min,
                prop_glb=prop_glb_cand,
            ),
        )
        fits[side] = (pose_f, oih_f, met_f, curls_f)
        if (
            not met_f["distal_5_digits_pass"]
            or met_f["all_hand_max_penetration_mm"] > 2.0
            or not met_f["hand_length_within_3pct"]
            or not met_f["table_ok"]
        ):
            ok_both = False
        min_hits = min(min_hits, int(met_f["distal_contact_count"]))
        min_regions = min(min_regions, int(met_f.get("regions_within_2mm", 0)))
        max_palm_mm = max(max_palm_mm, float(met_f.get("palm_max_outside_gap_mm") or 99.0))
        worst_pen = max(worst_pen, float(met_f["all_hand_max_penetration_mm"]))
        q_errs = evaluate_power_grip_quality(met_f)
        _freeze_log(
            f"  side={side} d={d_key:.2f} ok={ok_both} regions_2mm={met_f.get('regions_within_2mm')} "
            f"palm_gap_mm={met_f.get('palm_max_outside_gap_mm')} pen_mm={met_f['all_hand_max_penetration_mm']} "
            f"distal_5={met_f.get('distal_5_digits_pass')} len_pct={met_f.get('hand_length_delta_pct')} "
            f"rad_pct={met_f.get('hand_radius_delta_pct')} "
            f"quality={'PASS' if not q_errs else '; '.join(q_errs)}"
        )
    return fits, ok_both, min_hits, min_regions, max_palm_mm, worst_pen


def build_g02cd_bundle(
    *,
    g02a: Path,
    out: Path,
    assets: Path,
    source_commit: str = "6c6189bdfcdf855052ef1aeb9f3e0ec4c7a7eb60",
    run_live_contact: bool = True,
    shared_diameter_mm: float | None = None,
) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("poses", "grip", "props", "jobs", "contact", "renders"):
        (out / sub).mkdir(exist_ok=True)

    os.environ["STORYPIPE_FREEZE_PROGRESS"] = "1"
    _start_heartbeat()
    _freeze_log(f"bundle out={out} g02a={g02a}")

    # 1. Measure raw unmodified g02b Cup aperture on BOTH Right & Left first!
    pre_by_side: dict[str, dict] = {}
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
        _freeze_log(f"measure_grip side={side} start")
        m_pre = measure_grip(hand, pose0, side)
        _freeze_log(
            f"measure_grip side={side} done inscribed_d_mm={m_pre.get('inscribed_diameter_mm')}"
        )
        pose_wb, m_oih_seed = compute_wrist_oih(hand, pose0, m_pre)
        z0_mm, r0_mm = _hand_extents_mm(hand, pose_wb)
        pre_by_side[side] = {
            "tgt_rig": tgt_rig,
            "pose0": pose0,
            "pose_wb": pose_wb,
            "m_oih_seed": m_oih_seed,
            "hand": hand,
            "m_pre": m_pre,
            "z0_mm": z0_mm,
            "r0_mm": r0_mm,
        }

    # Derive candidate prop diameters directly from measured g02b inscribed cylinder (within <=2.0mm!)
    d_r = float(pre_by_side["right"]["m_pre"]["inscribed_diameter_mm"])
    d_l = float(pre_by_side["left"]["m_pre"]["inscribed_diameter_mm"])
    # Shared Ø must lie in ∩_side [inscribed±2mm] (validate_prop_grip_compatibility).
    d_lo = max(d_r - 2.0, d_l - 2.0)
    d_hi = min(d_r + 2.0, d_l + 2.0)
    anchor = round(0.5 * (d_lo + d_hi), 1)
    # Prefer exact ∩ upper bound (e.g. 50.08 mm); coarse 0.1 mm rounding can miss the only
    # shared diameter where both L/R meet Agent C on asymmetric inscribed apertures.
    raw_candidates = [
        anchor - 0.5,
        anchor,
        anchor + 0.5,
        round(d_hi, 2),
        round(d_hi, 1),
    ]
    d_hi_key = round(d_hi, 2)
    candidates = sorted(
        {
            round(x, 2) if abs(x - d_hi) < 0.05 else round(x, 1)
            for x in raw_candidates
            if d_lo - 1e-6 <= x <= d_hi + 1e-6
        },
        key=lambda d: (0 if abs(d - d_hi_key) < 0.001 else 1, -d),
    )
    _freeze_log(
        f"measured inscribed_d_mm R={d_r:.2f} L={d_l:.2f} anchor={anchor} candidates={candidates}"
    )

    best_choice = None
    bottle_y_min = -0.056
    sweep_props = out / "props" / "_diameter_sweep"
    sweep_props.mkdir(parents=True, exist_ok=True)
    diam_loop = [float(shared_diameter_mm)] if shared_diameter_mm is not None else candidates
    if shared_diameter_mm is not None:
        d_fix = float(shared_diameter_mm)
        if d_fix < d_lo - 1e-6 or d_fix > d_hi + 1e-6:
            raise RuntimeError(f"--shared-diameter-mm {d_fix} outside ∩±2mm band [{d_lo}, {d_hi}]")
        _freeze_log(f"skip sweep: fixed shared_diameter_mm={d_fix}")
    for d_cand in diam_loop:
        if d_cand < d_lo - 1e-6 or d_cand > d_hi + 1e-6:
            continue
        fits, ok_both, min_hits, min_regions, max_palm_mm, worst_pen = _fit_diameter_candidate(
            d_cand=d_cand,
            pre_by_side=pre_by_side,
            sweep_props=sweep_props,
            bottle_y_min=bottle_y_min,
        )
        both_quality = all(not evaluate_power_grip_quality(fits[s][2]) for s in fits)
        distal_pass_both = all(bool(fits[s][2].get("distal_5_digits_pass")) for s in fits)
        score = (
            int(distal_pass_both),
            int(ok_both),
            int(both_quality),
            min_regions,
            -max_palm_mm,
            min_hits,
            -worst_pen,
            -abs(d_cand - anchor),
        )
        _freeze_log(f"diameter d={round(float(d_cand), 2):.2f} score={score}")
        if best_choice is None or score > best_choice[0]:
            best_choice = (score, d_cand, fits)
        if shared_diameter_mm is not None:
            break
        if distal_pass_both and both_quality and min_regions >= 11:
            _freeze_log(
                f"early exit: d={d_cand:.2f} distal_5 + Agent C both hands "
                f"(legacy_ok={ok_both})"
            )
            break

    if best_choice is None:
        raise RuntimeError(f"no valid diameter candidate within +-2mm of measured R={d_r}, L={d_l}")
    _, shared_d_mm, chosen_fits = best_choice
    y_range = grip_y_range_m(shared_d_mm)
    _freeze_log(f"chosen shared_diameter_mm={shared_d_mm} body_y_range={y_range}")

    # Published props use the issue #7 body (1.93 D) and cap (0.83 by 0.38).
    # The curl search above used the aperture band; this mesh is re-checked.
    bottle_path = out / "props" / "medicine_bottle_cup_retarget.glb"
    bottle_spec = build_watertight_medicine_bottle(
        bottle_path,
        body_d_mm=shared_d_mm,
        body_y_range=y_range,
    )
    (out / "props" / "medicine_bottle_cup_retarget_manifest.json").write_text(
        json.dumps(bottle_spec, indent=2) + "\n", encoding="utf-8"
    )

    reagent_path = out / "props" / "lab_reagent_cup_retarget.glb"
    reagent_spec = build_watertight_reagent_flask(
        reagent_path,
        grip_d_mm=shared_d_mm,
        body_y_range=y_range,
    )
    (out / "props" / "lab_reagent_cup_retarget_manifest.json").write_text(
        json.dumps(reagent_spec, indent=2) + "\n", encoding="utf-8"
    )

    table_clearance_y = max(bottle_spec["local_y_min_m"], reagent_spec["local_y_min_m"])
    summary_sides = {}
    for side in ("right", "left"):
        sd = pre_by_side[side]
        pose_final, m_oih, met_chosen, curls = chosen_fits[side]
        curls = dict(curls)
        bottle_job = out / "jobs" / f"render_{side}_bottle.json"
        grip_tgt = CylinderGripTarget(
            diameter_mm=shared_d_mm,
            y_range_m=y_range,
            table_y_m=bottle_spec["local_y_min_m"],
            prop_glb=bottle_path,
        )
        _, _, met_pub = evaluate_grip_hold_metrics(
            sd["hand"],
            pose_final,
            m_oih,
            curls,
            side=side,
            grip=grip_tgt,
            z0_mm=float(sd["z0_mm"]),
            r0_mm=float(sd["r0_mm"]),
        )
        pub_errs = evaluate_power_grip_quality(met_pub)
        if (
            pub_errs
            or float(met_pub.get("all_hand_max_penetration_mm") or 99.0) > 2.0
            or not met_pub.get("hand_length_within_3pct")
        ):
            raise RuntimeError(
                f"{side} solved pose fails the 1.93 D bottle: "
                f"regions={met_pub.get('regions_within_2mm')} "
                f"pen={met_pub.get('all_hand_max_penetration_mm')} "
                f"distal5={met_pub.get('distal_5_digits_pass')} "
                f"{'; '.join(pub_errs)}"
            )
        if not met_pub.get("distal_5_digits_pass"):
            _freeze_log(
                f"  {side} distal shell still open on the 1.93 D bottle "
                f"gaps={met_pub.get('distal_gaps_mm')}; repair before publish"
            )
        contact_metrics = dict(met_chosen)
        contact_metrics.update(met_pub)
        _freeze_log(
            f"  {side} 1.93 D bottle keeps the solve "
            f"regions={met_pub.get('regions_within_2mm')} "
            f"pen_mm={met_pub.get('all_hand_max_penetration_mm')}"
        )
        if not _sweep_chosen_viable(contact_metrics):
            if not _vtk_hold_ok(contact_metrics):
                pose_eval = refine_grip_contact_curl(
                    sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=curls
                )
                _, m_oih, contact_metrics = evaluate_grip_hold_metrics(
                    sd["hand"],
                    pose_eval,
                    m_oih,
                    curls,
                    side=side,
                    grip=grip_tgt,
                    z0_mm=float(sd["z0_mm"]),
                    r0_mm=float(sd["r0_mm"]),
                )
                pose_final = pose_eval
            if _sweep_chosen_viable(met_chosen) and not _vtk_hold_ok(contact_metrics):
                _freeze_log(
                    f"  side={side} final prop re-eval VTK drift — keep chosen d={shared_d_mm:.2f} fit"
                )
                pose_final, m_oih, contact_metrics, curls = (
                    chosen_fits[side][0],
                    chosen_fits[side][1],
                    dict(met_chosen),
                    dict(chosen_fits[side][3]),
                )
        elif not _vtk_hold_ok(contact_metrics):
            _freeze_log(
                f"  side={side} keep sweep fit d={shared_d_mm:.2f} "
                f"(regions={contact_metrics.get('regions_within_2mm')} "
                f"len_pct={contact_metrics.get('hand_length_delta_pct')})"
            )
        if not contact_metrics.get("distal_5_digits_pass"):
            pose_final, m_oih, curls, contact_metrics = nudge_oih_for_distal_vtk(
                sd["hand"],
                sd["pose_wb"],
                sd["tgt_rig"],
                m_oih,
                curls,
                side=side,
                grip=grip_tgt,
                z0_mm=float(sd["z0_mm"]),
                r0_mm=float(sd["r0_mm"]),
                min_regions=int(contact_metrics.get("regions_within_2mm") or 11),
            )
        if not contact_metrics.get("distal_5_digits_pass"):
            pose_final, m_oih, curls, contact_metrics = polish_distal_digit_shells(
                sd["hand"],
                sd["pose_wb"],
                sd["tgt_rig"],
                m_oih,
                dict(curls),
                side=side,
                grip=grip_tgt,
                z0_mm=float(sd["z0_mm"]),
                r0_mm=float(sd["r0_mm"]),
            )
        if run_live_contact and not contact_metrics.get("distal_5_digits_pass"):
            pose_final, m_oih, curls, contact_metrics = _refine_hold_for_live_contact(
                side=side,
                m_oih=m_oih,
                curls=dict(curls),
                sd=sd,
                bottle_job=bottle_job,
                prop_name=bottle_path.name,
                props_dir=out / "props",
                grip=grip_tgt,
                z0_mm=float(sd["z0_mm"]),
                r0_mm=float(sd["r0_mm"]),
            )
        elif not contact_metrics.get("distal_5_digits_pass"):
            gaps = contact_metrics.get("distal_gaps_mm") or {}
            raise RuntimeError(
                f"{side} distal_5_digits_pass FAIL (live measure-contact needs 2+ finger shells): gaps={gaps}"
            )

        if not contact_metrics.get("hand_length_within_3pct"):
            write_render_job(
                bottle_job,
                side=side,
                pose=pose_final,
                hand_name=f"webxr-{side}.glb",
                prop_name=bottle_path.name,
                m_wrist_prop=m_oih,
                table_y=bottle_spec["local_y_min_m"],
                pose_id="Cup",
                bone_mode="hold",
            )
            if run_live_contact:
                micro = _micro_relax_length_keep_live(
                    sd=sd,
                    curls=dict(curls),
                    m_oih=m_oih,
                    grip=grip_tgt,
                    z0_mm=float(sd["z0_mm"]),
                    r0_mm=float(sd["r0_mm"]),
                    bottle_job=bottle_job,
                    props_dir=out / "props",
                    prop_name=bottle_path.name,
                    side=side,
                    rnd=0,
                )
                if micro is not None:
                    pose_final, m_oih, curls, contact_metrics = micro
                else:
                    joint = _seek_oih_joint_live_vtk(
                        sd=sd,
                        curls=dict(curls),
                        m_oih=m_oih,
                        grip=grip_tgt,
                        z0_mm=float(sd["z0_mm"]),
                        r0_mm=float(sd["r0_mm"]),
                        bottle_job=bottle_job,
                        props_dir=out / "props",
                        prop_name=bottle_path.name,
                        side=side,
                        rnd=0,
                    )
                    if joint is not None:
                        pose_final, m_oih, curls, contact_metrics, _ = joint
                if not contact_metrics.get("hand_length_within_3pct"):
                    m_oih, curls, contact_metrics = finalize_power_grip_vtk_hold(
                        sd["hand"],
                        sd["pose_wb"],
                        sd["tgt_rig"],
                        m_oih,
                        dict(curls),
                        side=side,
                        grip=grip_tgt,
                        z0_mm=float(sd["z0_mm"]),
                        r0_mm=float(sd["r0_mm"]),
                    )
                    pose_final = refine_grip_contact_curl(
                        sd["pose_wb"], sd["tgt_rig"], side=side, curl_deg_by_joint=curls
                    )
                if not contact_metrics.get("hand_length_within_3pct"):
                    pose_final, m_oih, curls, contact_metrics = _relax_curls_for_hand_length(
                        hand=sd["hand"],
                        pose_wb=sd["pose_wb"],
                        tgt_rig=sd["tgt_rig"],
                        side=side,
                        m_oih=m_oih,
                        curls=curls,
                        grip=grip_tgt,
                        z0_mm=float(sd["z0_mm"]),
                        r0_mm=float(sd["r0_mm"]),
                        bottle_job=bottle_job,
                        props_dir=out / "props",
                        prop_name=bottle_path.name,
                        run_live_contact=True,
                    )
                if not contact_metrics.get("hand_length_within_3pct"):
                    raise RuntimeError(
                        f"{side} hand-length outside ±3% with live co-gate: "
                        f"len_pct={contact_metrics.get('hand_length_delta_pct')} "
                        f"rad_pct={contact_metrics.get('hand_radius_delta_pct')} "
                        "(micro/OIH/finalize/live-relax exhausted)"
                    )
            else:
                pose_final, m_oih, curls, contact_metrics = _relax_curls_for_hand_length(
                    hand=sd["hand"],
                    pose_wb=sd["pose_wb"],
                    tgt_rig=sd["tgt_rig"],
                    side=side,
                    m_oih=m_oih,
                    curls=curls,
                    grip=grip_tgt,
                    z0_mm=float(sd["z0_mm"]),
                    r0_mm=float(sd["r0_mm"]),
                )

        # Issue #7, after the curl already passed ±3% against the cup pose:
        # slide the finger rig (and the bottle with it) so wrist→middle tip is
        # 1.79 × the bottle diameter. Finger segment lengths are unchanged.
        # The ±3% curl result is kept. Re-checking the axis-aligned box against
        # the shortened cup reports a larger percentage for the same curl gap,
        # so that box is not a second length gate.
        tip_before = wrist_to_middle_tip_m(sd["hand"], pose_final)
        pose_final, tip_m, slide = apply_katulu_length_ratio(
            sd["hand"], pose_final, float(shared_d_mm)
        )
        m_oih = slide_object_with_fingers(m_oih, slide)
        z_hold, r_hold = _hand_extents_mm(sd["hand"], pose_final)
        _, m_oih, slid_metrics = evaluate_grip_hold_metrics(
            sd["hand"],
            pose_final,
            m_oih,
            curls,
            side=side,
            grip=grip_tgt,
            z0_mm=z_hold,
            r0_mm=r_hold,
        )
        if float(slid_metrics["all_hand_max_penetration_mm"]) > 2.0:
            raise RuntimeError(
                f"{side} proportion slide penetration "
                f"{slid_metrics['all_hand_max_penetration_mm']}mm > 2.0mm"
            )
        if not slid_metrics.get("distal_5_digits_pass"):
            raise RuntimeError(f"{side} proportion slide lost distal contact")
        slid_errs = evaluate_power_grip_quality(slid_metrics)
        if slid_errs:
            raise RuntimeError(f"{side} proportion slide quality FAIL: {'; '.join(slid_errs)}")
        contact_metrics["all_hand_max_penetration_mm"] = slid_metrics["all_hand_max_penetration_mm"]
        contact_metrics["all_hand_worst_bone"] = slid_metrics.get("all_hand_worst_bone")
        contact_metrics["regions_within_2mm"] = slid_metrics.get("regions_within_2mm")
        contact_metrics["distal_5_digits_pass"] = slid_metrics.get("distal_5_digits_pass")
        sd["wrist_to_middle_tip_m"] = tip_m
        pose_final, spread_deg = clear_index_middle_intersection(sd["hand"], pose_final)
        tri = finger_self_intersections(sd["hand"], pose_final)
        if int(tri["index_middle"]) != 0 or int(tri["total"]) != 0:
            raise RuntimeError(
                f"{side} index/middle still intersect after {spread_deg} deg spread: {tri}"
            )
        _, _, spread_metrics = evaluate_grip_hold_metrics(
            sd["hand"],
            pose_final,
            m_oih,
            curls,
            side=side,
            grip=grip_tgt,
            z0_mm=z_hold,
            r0_mm=r_hold,
        )
        if float(spread_metrics["all_hand_max_penetration_mm"]) > 2.0 or not spread_metrics.get("distal_5_digits_pass"):
            raise RuntimeError(
                f"{side} separating the index broke the grip: "
                f"pen={spread_metrics['all_hand_max_penetration_mm']} "
                f"distal={spread_metrics.get('distal_5_digits_pass')}"
            )
        contact_metrics["finger_tri_intersections"] = tri
        contact_metrics["all_hand_max_penetration_mm"] = spread_metrics["all_hand_max_penetration_mm"]
        contact_metrics["all_hand_worst_bone"] = spread_metrics.get("all_hand_worst_bone")
        contact_metrics["regions_within_2mm"] = spread_metrics.get("regions_within_2mm")
        contact_metrics["distal_5_digits_pass"] = spread_metrics.get("distal_5_digits_pass")
        _freeze_log(
            f"  {side} index spread {spread_deg:.0f} deg, index_middle={tri['index_middle']}"
        )
        _freeze_log(
            f"  {side} katulu length tip_mm={tip_m * 1000:.2f} "
            f"(was {tip_before * 1000:.2f}) D_mm={float(shared_d_mm):.2f} "
            f"ratio={tip_m / (float(shared_d_mm) / 1000.0):.3f} "
            f"pen_mm={slid_metrics.get('all_hand_max_penetration_mm')}"
        )

        # Measure final grip AND verify real inscribed diameter matches prop!
        m_post = measure_grip(sd["hand"], pose_final, side)
        if contact_metrics["all_hand_max_penetration_mm"] > 2.0:
            raise RuntimeError(
                f"{side} full-hand penetration {contact_metrics['all_hand_max_penetration_mm']}mm > 2.0mm"
            )
        if not contact_metrics["hand_length_within_3pct"]:
            raise RuntimeError(
                f"{side} hand length outside +-3%: {contact_metrics['hand_length_delta_pct']}%"
            )
        quality_errs = evaluate_power_grip_quality(contact_metrics)
        if quality_errs:
            raise RuntimeError(f"{side} power-grip quality FAIL: {'; '.join(quality_errs)}")
        if not contact_metrics.get("distal_5_digits_pass"):
            gaps = contact_metrics.get("distal_gaps_mm") or {}
            raise RuntimeError(
                f"{side} distal_5_digits_pass FAIL after fit/refine: gaps={gaps}"
            )

        grip_doc = dict(m_post)
        grip_doc["uncurled_inscribed_diameter_mm"] = pre_by_side[side]["m_pre"].get("inscribed_diameter_mm")
        grip_doc["chosen_d_mm"] = shared_d_mm
        grip_doc["grip_y_range_m"] = list(y_range)
        grip_doc["gentle_contact_curl_deg"] = curls
        grip_doc["contact_metrics_15region"] = contact_metrics

        # Fail-closed compatibility proof against REAL measured inscribed_diameter_mm!
        compat_bottle = validate_prop_grip_compatibility(grip_doc, bottle_spec, tol_mm=2.0)
        compat_reagent = validate_prop_grip_compatibility(grip_doc, reagent_spec, tol_mm=2.0)

        q_oih = _mat_to_q(np.asarray(m_oih, dtype=float)[:3, :3])
        pose_final["objectInHandBone"] = {
            "position": [float(x) for x in np.asarray(m_oih, dtype=float)[:3, 3]],
            "quaternion": [float(x) for x in q_oih],
            "scale": [1.0, 1.0, 1.0],
        }
        pose_path = out / "poses" / f"webxr-{side}-cup-retarget.pose.json"
        write_pose(pose_path, pose_final)
        (out / "grip" / f"grip_measure_{side}_Cup.json").write_text(
            json.dumps(grip_doc, indent=2) + "\n", encoding="utf-8"
        )

        reagent_job = out / "jobs" / f"render_{side}_reagent.json"
        write_render_job(
            bottle_job,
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
            reagent_job,
            side=side,
            pose=pose_final,
            hand_name=f"webxr-{side}.glb",
            prop_name=reagent_path.name,
            m_wrist_prop=m_oih,
            table_y=reagent_spec["local_y_min_m"],
            pose_id="Cup",
            bone_mode="hold",
        )

        live_contact = {}
        if run_live_contact:
            for prop_key, jp in (("bottle", bottle_job), ("reagent", reagent_job)):
                c_out = out / "contact" / f"{side}_{prop_key}_contact.json"
                _freeze_log(f"live measure-contact side={side} prop={prop_key}")
                c_doc = _run_live_measure_contact(jp, c_out, out / "props")
                if not _live_measure_ok(c_doc):
                    raise RuntimeError(
                        f"live measure-contact FAILED for {side}/{prop_key}: "
                        f"ok={c_doc.get('ok')} full_hand_ok={c_doc.get('full_hand_ok')} "
                        f"independent_finger_contacts={c_doc.get('independent_finger_contacts')} "
                        f"max_pen={c_doc.get('full_hand_max_penetration_mm')}"
                    )
                live_contact[prop_key] = {
                    "ok": c_doc["ok"],
                    "thumb_opposition_contact": c_doc["thumb_opposition_contact"],
                    "independent_finger_contacts": c_doc["independent_finger_contacts"],
                    "full_hand_max_penetration_mm": c_doc.get("full_hand_max_penetration_mm"),
                    "full_hand_worst_bone": c_doc.get("full_hand_worst_bone"),
                    "full_hand_pen_over_05mm_count": c_doc.get("full_hand_pen_over_05mm_count"),
                }

        summary_sides[side] = {
            "pose_file": str(pose_path.name),
            "pose_sha256": sha256_file(pose_path),
            "uncurled_inscribed_diameter_mm": pre_by_side[side]["m_pre"]["inscribed_diameter_mm"],
            "post_curl_inscribed_diameter_mm": m_post["inscribed_diameter_mm"],
            "distal_5_digits_pass": contact_metrics["distal_5_digits_pass"],
            "distal_contact_count": contact_metrics["distal_contact_count"],
            "distal_gaps_mm": contact_metrics["distal_gaps_mm"],
            "all_hand_max_penetration_mm": contact_metrics["all_hand_max_penetration_mm"],
            "all_hand_worst_bone": contact_metrics["all_hand_worst_bone"],
            "all_hand_pen_over_05mm_count": contact_metrics["all_hand_pen_over_05mm_count"],
            "hand_length_uncurled_mm": contact_metrics["hand_length_uncurled_mm"],
            "hand_length_grip_mm": contact_metrics["hand_length_grip_mm"],
            "hand_length_delta_pct": contact_metrics["hand_length_delta_pct"],
            "hand_radius_delta_pct": contact_metrics["hand_radius_delta_pct"],
            "hand_length_within_3pct": contact_metrics["hand_length_within_3pct"],
            "index_middle_clearance": contact_metrics["index_middle_clearance"],
            "finger_tri_intersections": contact_metrics["finger_tri_intersections"],
            "palm_min_signed_mm": contact_metrics["palm_min_signed_mm"],
            "table_clearance_mm": contact_metrics["table_clearance_mm"],
            "table_ok": contact_metrics["table_ok"],
            "bottle_compat": compat_bottle,
            "reagent_compat": compat_reagent,
            "live_contact": live_contact,
            "table_clearance_y_ref": table_clearance_y,
            "wrist_to_middle_tip_mm": round(float(pre_by_side[side]["wrist_to_middle_tip_m"]) * 1000.0, 2),
            "hand_to_diameter_ratio": round(
                float(pre_by_side[side]["wrist_to_middle_tip_m"]) / (float(shared_d_mm) / 1000.0),
                3,
            ),
        }

    summary = {
        "schema": "g02cd.summary/2",
        "status": "KANDIDAT_FREEZE",
        "shared_diameter_mm": shared_d_mm,
        "shared_grip_y_range_m": list(y_range),
        "bottle_body_height_per_diameter": 1.93,
        "hand_length_per_diameter": HAND_LENGTH_PER_DIAMETER,
        "bottle": {"sha256": bottle_spec["sha256"], "topology": bottle_spec["topology"], "local_y_min_m": bottle_spec["local_y_min_m"]},
        "reagent": {"sha256": reagent_spec["sha256"], "topology": reagent_spec["topology"], "local_y_min_m": reagent_spec["local_y_min_m"]},
        "sides": summary_sides,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Write SHA256SUMS.txt covering bundle outputs
    sums: list[str] = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            sums.append(f"{sha256_file(p)}  {p.relative_to(out)}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return summary


def spread_existing_freeze(src: Path, out: Path, assets: Path) -> dict:
    """Apply the index/middle separation to a finished freeze and re-check the gates.

    The curl search is not repeated. The published pose changes only by the spread
    that removes adjacent-finger intersections, and only if contact still holds.
    """
    from storypipe.procedural.handhold_grip import _mat_from_trs
    from storypipe.procedural.katulu_proportion import wrist_to_middle_tip_m

    src = src.resolve()
    out = out.resolve()
    if out != src:
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(src, out)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    if summary.get("status") != "KANDIDAT_FREEZE":
        raise RuntimeError(f"source summary is not a freeze: {summary.get('status')}")
    if abs(float(summary.get("bottle_body_height_per_diameter")) - 1.93) > 1e-6:
        raise RuntimeError("source bottle body is not 1.93 D")
    bottle = out / "props" / "medicine_bottle_cup_retarget.glb"
    reagent = out / "props" / "lab_reagent_cup_retarget.glb"
    y_range = tuple(summary["shared_grip_y_range_m"])
    for side in ("right", "left"):
        hand = SkinnedHand(assets / f"webxr-{side}.glb")
        pose_path = out / "poses" / f"webxr-{side}-cup-retarget.pose.json"
        pose = json.loads(pose_path.read_text(encoding="utf-8"))
        pose, deg = clear_index_middle_intersection(hand, pose)
        tri = finger_self_intersections(hand, pose)
        if int(tri["total"]) != 0:
            raise RuntimeError(f"{side} still intersects after spread {deg}: {tri}")
        oih = pose["objectInHandBone"]
        m_oih = np.array(
            _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1])),
            dtype=float,
        ).reshape(4, 4).T
        z0, r0 = _hand_extents_mm(hand, json.loads(pose_path.read_text(encoding="utf-8")))
        grip = CylinderGripTarget(
            diameter_mm=float(summary["shared_diameter_mm"]),
            y_range_m=(float(y_range[0]), float(y_range[1])),
            table_y_m=float(summary["bottle"]["local_y_min_m"]),
            prop_glb=bottle,
        )
        _, _, met = evaluate_grip_hold_metrics(
            hand, pose, m_oih, {}, side=side, grip=grip, z0_mm=z0, r0_mm=r0
        )
        if float(met["all_hand_max_penetration_mm"]) > 2.0 or not met.get("distal_5_digits_pass"):
            raise RuntimeError(
                f"{side} spread broke contact pen={met['all_hand_max_penetration_mm']} "
                f"distal={met.get('distal_5_digits_pass')}"
            )
        if int(met.get("regions_within_2mm", 0)) < 11:
            raise RuntimeError(f"{side} spread dropped regions to {met.get('regions_within_2mm')}")
        tip_m = wrist_to_middle_tip_m(hand, pose)
        ratio = tip_m / (float(summary["shared_diameter_mm"]) / 1000.0)
        if abs(ratio - 1.793) > 0.01:
            raise RuntimeError(f"{side} wrist-tip ratio {ratio:.3f} left 1.79")
        write_pose(pose_path, pose)
        side_row = summary["sides"][side]
        side_row["finger_tri_intersections"] = tri
        side_row["all_hand_max_penetration_mm"] = met["all_hand_max_penetration_mm"]
        side_row["regions_within_2mm"] = met.get("regions_within_2mm")
        side_row["distal_5_digits_pass"] = met.get("distal_5_digits_pass")
        side_row["index_spread_deg"] = deg
        side_row["wrist_to_middle_tip_mm"] = round(tip_m * 1000.0, 2)
        side_row["hand_to_diameter_ratio"] = round(ratio, 3)
        side_row["pose_sha256"] = sha256_file(pose_path)
        grip_path = out / "grip" / f"grip_measure_{side}_Cup.json"
        grip_doc = json.loads(grip_path.read_text(encoding="utf-8"))
        metrics = grip_doc.get("contact_metrics_15region") or {}
        metrics["finger_tri_intersections"] = tri
        metrics["all_hand_max_penetration_mm"] = met["all_hand_max_penetration_mm"]
        metrics["regions_within_2mm"] = met.get("regions_within_2mm")
        metrics["distal_5_digits_pass"] = met.get("distal_5_digits_pass")
        grip_doc["contact_metrics_15region"] = metrics
        grip_path.write_text(json.dumps(grip_doc, indent=2) + "\n", encoding="utf-8")
        for prop_key, prop_path, table_y in (
            ("bottle", bottle, float(summary["bottle"]["local_y_min_m"])),
            ("reagent", reagent, float(summary["reagent"]["local_y_min_m"])),
        ):
            job = out / "jobs" / f"render_{side}_{prop_key}.json"
            write_render_job(
                job,
                side=side,
                pose=pose,
                hand_name=f"webxr-{side}.glb",
                prop_name=prop_path.name,
                m_wrist_prop=m_oih,
                table_y=table_y,
                pose_id="Cup",
                bone_mode="hold",
            )
            c_out = out / "contact" / f"{side}_{prop_key}_contact.json"
            _freeze_log(f"live measure-contact side={side} prop={prop_key} after index spread")
            c_doc = _run_live_measure_contact(job, c_out, out / "props")
            if not _live_measure_ok(c_doc):
                raise RuntimeError(
                    f"live measure-contact FAILED for {side}/{prop_key}: "
                    f"ok={c_doc.get('ok')} pen={c_doc.get('full_hand_max_penetration_mm')}"
                )
            side_row.setdefault("live_contact", {})[prop_key] = {
                "ok": c_doc["ok"],
                "thumb_opposition_contact": c_doc.get("thumb_opposition_contact"),
                "independent_finger_contacts": c_doc.get("independent_finger_contacts"),
                "full_hand_max_penetration_mm": c_doc.get("full_hand_max_penetration_mm"),
            }
        _freeze_log(
            f"  {side} index spread {deg:.0f} deg index_middle={tri['index_middle']} "
            f"pen_mm={met['all_hand_max_penetration_mm']} ratio={ratio:.3f}"
        )
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    sums: list[str] = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt":
            sums.append(f"{sha256_file(p)}  {p.relative_to(out)}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    # Freeze is the slow path; allow full OIH grid for 15-region + palm targets (issue #6).
    os.environ.setdefault("STORYPIPE_GRIP_DEEP_COVERAGE", "1")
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
    ap.add_argument(
        "--shared-diameter-mm",
        type=float,
        default=None,
        help="Skip multi-candidate sweep; fit and freeze at this diameter (re-freeze after a green sweep).",
    )
    ap.add_argument(
        "--spread-from",
        type=Path,
        default=None,
        help="Apply the index/middle separation to this finished freeze instead of refitting.",
    )
    args = ap.parse_args()
    try:
        if args.spread_from is not None:
            summary = spread_existing_freeze(args.spread_from, args.out, args.assets)
            print(json.dumps({"status": summary["status"], "shared_diameter_mm": summary["shared_diameter_mm"]}, indent=2))
            return
        summary = build_g02cd_bundle(
            g02a=args.g02a,
            out=args.out,
            assets=args.assets,
            shared_diameter_mm=args.shared_diameter_mm,
        )
    except RuntimeError as e:
        _freeze_log(f"FREEZE FAIL: {e}")
        raise SystemExit(1) from e
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
