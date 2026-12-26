"""Shared optimization context for power-grip cylinder fitting."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from ..hand_protocol import SkinnedHand

import numpy as np

from ..grip_contact_metrics import REGION_BONES_15
from ..retarget_godot_webxr import refine_grip_contact_curl
from .geometry import (
    CylinderGripTarget,
    _hand_extents_mm,
    _rot_xz,
    hard_constraints_allow,
)
from .intersections import _measure_all_finger_self_intersections

COVERAGE_JOINTS: tuple[str, ...] = (
    "wrist",
    "thumb-metacarpal",
    "thumb-phalanx-proximal",
    "index-finger-phalanx-proximal",
    "index-finger-phalanx-intermediate",
    "middle-finger-phalanx-proximal",
    "middle-finger-phalanx-intermediate",
    "ring-finger-phalanx-proximal",
    "ring-finger-phalanx-intermediate",
    "pinky-finger-phalanx-proximal",
    "pinky-finger-phalanx-intermediate",
)

DIST_BONES: tuple[str, ...] = (
    "thumb-phalanx-distal",
    "index-finger-phalanx-distal",
    "middle-finger-phalanx-distal",
    "ring-finger-phalanx-distal",
    "pinky-finger-phalanx-distal",
)


def _fit_progress(side: str, msg: str) -> None:
    if os.environ.get("STORYPIPE_FREEZE_PROGRESS") != "1":
        return
    print(f"[g02cd_freeze] fit side={side} {msg}", flush=True)


@dataclass
class FitContext:
    """Mutable state carried across power-grip fitting phases."""

    hand: SkinnedHand
    tgt_rig: dict
    m_oih0: np.ndarray
    side: str
    grip: CylinderGripTarget
    z0_mm: float
    r0_mm: float
    table_y: float
    max_pen_m: float
    len_floor: float
    dom_name: np.ndarray
    signed_dist: Callable[[np.ndarray], np.ndarray]
    thumb_mask: np.ndarray
    thumb_mc_m: np.ndarray
    idx_m: np.ndarray
    mid_m: np.ndarray
    rng_m: np.ndarray
    pnk_m: np.ndarray
    palm_mask: np.ndarray
    pose_base: dict
    best_splay: tuple[float, float] = (0.0, 0.0)
    base_tx: float = 0.0
    base_ty: float = 0.0
    base_tz: float = 0.0
    base_rx: float = 0.0
    base_rz: float = 0.0
    m_oih_new: np.ndarray = field(default_factory=lambda: np.eye(4, dtype=float))
    curls: dict[str, float] = field(default_factory=dict)
    oih_shift_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    oih_drx: float = 0.0
    oih_drz: float = 0.0
    best_regions: int = 0
    best_palm: float = 0.0
    best_pen: float = 0.0

    def eval_curls(self, curls: dict[str, float]) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
        p = refine_grip_contact_curl(self.pose_base, self.tgt_rig, side=self.side, curl_deg_by_joint=curls) if curls else self.pose_base
        loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in p["bones"]}
        vp, wm = self.hand.skin(loc)
        m_b = np.linalg.inv(wm[self.hand.name["wrist"]] @ self.m_oih_new)
        vw = (m_b[:3, :3] @ vp.T).T + m_b[:3, 3]
        return self.signed_dist(vw), vw, vp, p

    def metrics_from_state(
        self, m_oih_use: np.ndarray, curls_use: dict[str, float]
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict, float]:
        p = refine_grip_contact_curl(self.pose_base, self.tgt_rig, side=self.side, curl_deg_by_joint=curls_use) if curls_use else self.pose_base
        loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in p["bones"]}
        vp, wm = self.hand.skin(loc)
        mb = np.linalg.inv(wm[self.hand.name["wrist"]] @ m_oih_use)
        vw = (mb[:3, :3] @ vp.T).T + mb[:3, 3]
        sdf = self.signed_dist(vw)
        palm_gap_m = float(np.min(sdf[self.palm_mask][sdf[self.palm_mask] > 0])) if np.any(sdf[self.palm_mask] > 0) else 0.0
        return sdf, vw, vp, p, palm_gap_m

    def m_oih_from_shift(
        self, tx_mm: float = 0.0, ty_mm: float = 0.0, tz_mm: float = 0.0, drx: float = 0.0, drz: float = 0.0
    ) -> np.ndarray:
        t_try = np.eye(4, dtype=float)
        t_try[:3, :3] = _rot_xz(self.base_rx + drx, self.base_rz + drz)
        t_try[:3, 3] = np.array(
            [self.base_tx + tx_mm / 1000.0, self.base_ty + ty_mm / 1000.0, self.base_tz + tz_mm / 1000.0],
            dtype=float,
        )
        return self.m_oih0 @ np.linalg.inv(t_try)

    def nudge_oih(self, m_cur: np.ndarray, dx_mm: float, dy_mm: float, dz_mm: float) -> np.ndarray:
        t_n = np.eye(4, dtype=float)
        t_n[:3, 3] = np.array([dx_mm, dy_mm, dz_mm], dtype=float) / 1000.0
        return m_cur @ np.linalg.inv(t_n)

    def region_count(self, sdf: np.ndarray) -> int:
        return sum(
            1
            for bone in REGION_BONES_15
            if np.any(self.dom_name == bone) and float(np.abs(sdf[self.dom_name == bone]).min()) <= 0.002
        )

    def phys_ok(self, sdf: np.ndarray, vw: np.ndarray, vp: np.ndarray, pt: dict) -> bool:
        zt, rt = _hand_extents_mm(self.hand, pt)
        hits = int(_measure_all_finger_self_intersections(vp, self.hand.idx, self.dom_name)["total"])
        pen_mm = float(-sdf.min()) * 1000.0
        if not hard_constraints_allow(pen_mm=pen_mm, self_intersections=hits):
            return False
        len_slack = float(self.grip.length_slack_pct)
        z_lo, z_hi = (1.0 - len_slack) * self.z0_mm, (1.0 + len_slack) * self.z0_mm
        r_lo, r_hi = (1.0 - len_slack) * self.r0_mm, (1.0 + len_slack) * self.r0_mm
        if zt < z_lo or zt > z_hi or rt < r_lo or rt > r_hi:
            return False
        return float(vw[:, 1].min()) >= self.table_y + 0.0005

    def snapshot(self, m_oih_use: np.ndarray, curls_use: dict[str, float]) -> tuple[int, float, float]:
        sdf, _vw, _vp, _pt, palm_gap = self.metrics_from_state(m_oih_use, curls_use)
        pen = max(0.0, -float(sdf.min())) * 1000.0
        return self.region_count(sdf), palm_gap, pen

    def better(self, regions: int, palm_gap: float, pen: float) -> bool:
        palm_tgt = 0.002
        if regions > self.best_regions:
            return True
        if regions < self.best_regions:
            return False
        palm_better = palm_gap + 1e-6 < self.best_palm
        if regions >= 11:
            if palm_gap <= palm_tgt + 1e-6 and self.best_palm > palm_tgt + 1e-6:
                return True
            if palm_better:
                return True
        elif regions >= 10 and palm_better and palm_gap <= max(self.best_palm, palm_tgt + 0.002):
            return True
        elif palm_better:
            return True
        return abs(palm_gap - self.best_palm) < 1e-6 and pen + 1e-6 < self.best_pen

    def joints_missing_shell(self, sdf: np.ndarray) -> list[str]:
        return [
            j
            for j in COVERAGE_JOINTS
            if np.any(self.dom_name == j) and float(np.abs(sdf[self.dom_name == j]).min()) > 0.002
        ]

    def polish_curls_for_oih(
        self, m_try: np.ndarray, start_c: dict[str, float], *, joints: list[str] | None = None
    ) -> tuple[dict[str, float], int, float, float] | None:
        test_c = dict(start_c)
        for joint in joints or COVERAGE_JOINTS:
            lo, hi, pick = 0.0, 28.0, 0.0
            for _ in range(8):
                mid = 0.5 * (lo + hi)
                tc = dict(test_c)
                tc[joint] = round(tc.get(joint, 0.0) + mid, 2)
                sdf, vw, vp, pt, _ = self.metrics_from_state(m_try, tc)
                if self.phys_ok(sdf, vw, vp, pt):
                    pick = mid
                    lo = mid
                else:
                    hi = mid
            if pick > 0.05:
                test_c[joint] = round(test_c.get(joint, 0.0) + pick, 2)
        sdf, vw, vp, pt, palm_gap_m = self.metrics_from_state(m_try, test_c)
        if not self.phys_ok(sdf, vw, vp, pt):
            return None
        return test_c, self.region_count(sdf), palm_gap_m, max(0.0, -float(sdf.min())) * 1000.0

    def distal_gaps_mm(self, sdf: np.ndarray) -> dict[str, float]:
        return {
            b: float(np.abs(sdf[self.dom_name == b]).min()) * 1000.0
            for b in DIST_BONES[1:]
            if np.any(self.dom_name == b)
        }

    def finger_shell_hits(self, sdf: np.ndarray) -> int:
        return sum(
            1
            for b in DIST_BONES[1:]
            if np.any(self.dom_name == b) and float(np.abs(sdf[self.dom_name == b]).min()) <= 0.002
        )
