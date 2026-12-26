"""Orchestrator for cylindrical power-grip pose fitting."""
from __future__ import annotations

import json
from ..hand_protocol import SkinnedHand

import numpy as np

from .context import FitContext, _fit_progress
from .geometry import CylinderGripTarget, _grip_sdf_fn, _hand_extents_mm
from .phase_align import run_splay_and_phase1
from .phase_chase import run_region_chase
from .phase_close import run_phase2_close
from .phase_coupled import run_phase3_coupled
from .phase_distal import run_distal_and_finalize
from .phase_palm import run_palm_closure


def fit_power_grip_cylinder(
    hand: SkinnedHand,
    pose0: dict,
    tgt_rig: dict,
    m_oih0: np.ndarray,
    *,
    side: str,
    grip: CylinderGripTarget,
) -> tuple[dict, np.ndarray, dict, dict]:
    """Fit cylindrical grip zone into Cup pose with full-hand penetration cap and length slack."""
    _fit_progress(side, "begin")
    z0_mm, r0_mm = _hand_extents_mm(hand, pose0)
    dom_row = np.argmax(hand.W, axis=1)
    dom_j = hand.J[np.arange(len(hand.pos)), dom_row]
    dom_name = np.array([hand.nodes[hand.joints[int(ji)]]["name"] for ji in dom_j])
    ctx = FitContext(
        hand=hand,
        tgt_rig=tgt_rig,
        m_oih0=m_oih0,
        side=side,
        grip=grip,
        z0_mm=z0_mm,
        r0_mm=r0_mm,
        table_y=float(grip.table_y_m),
        max_pen_m=float(grip.max_penetration_m),
        len_floor=1.0 - float(grip.length_slack_pct),
        dom_name=dom_name,
        signed_dist=_grip_sdf_fn(grip),
        thumb_mask=np.isin(dom_name, ["thumb-phalanx-proximal", "thumb-phalanx-distal", "thumb-tip"]),
        thumb_mc_m=dom_name == "thumb-metacarpal",
        idx_m=dom_name == "index-finger-phalanx-distal",
        mid_m=dom_name == "middle-finger-phalanx-distal",
        rng_m=dom_name == "ring-finger-phalanx-distal",
        pnk_m=dom_name == "pinky-finger-phalanx-distal",
        palm_mask=np.isin(
            dom_name,
            [
                "wrist",
                "thumb-metacarpal",
                "index-finger-metacarpal",
                "middle-finger-metacarpal",
                "ring-finger-metacarpal",
                "pinky-finger-metacarpal",
            ],
        ),
        pose_base=json.loads(json.dumps(pose0)),
    )
    pre_curl = run_splay_and_phase1(ctx)
    run_phase2_close(ctx, pre_curl)
    run_phase3_coupled(ctx)
    run_palm_closure(ctx)
    run_region_chase(ctx)
    return run_distal_and_finalize(ctx)
