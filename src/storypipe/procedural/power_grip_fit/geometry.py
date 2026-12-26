"""Pure grip-zone SDF, rotation, constraint, and contact-metric helpers."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, TypeVar

from ..hand_protocol import SkinnedHand

_StateT = TypeVar("_StateT")

import numpy as np

# Search pruning only — VTK/live gates stay at 2.0 mm (never 2.05).
_SEARCH_PEN_CAP_MM = 2.0 + 1e-6


@dataclass(frozen=True)
class CylinderGripTarget:
    """Prop-agnostic inscribed cylinder for power-grip fit."""

    diameter_mm: float
    y_range_m: tuple[float, float]
    table_y_m: float = 0.0
    max_penetration_m: float = 0.00045
    length_slack_pct: float = 0.03
    prop_glb: Path | None = None


def final_mesh_proof_status(grip: CylinderGripTarget) -> str:
    """Final contact proof needs the real prop mesh and VTK. Otherwise it stays BLOCKED.

    The analytic cylinder may still steer a search. It is not the published proof.
    """
    if grip.prop_glb is None or not Path(grip.prop_glb).is_file():
        return "BLOCKED"
    from storypipe.procedural.spatial_mesh_qc import vtk_available

    if not vtk_available():
        return "BLOCKED"
    return "vtk"


def _grip_sdf_fn(grip: CylinderGripTarget) -> Callable[[np.ndarray], np.ndarray]:
    """Signed distance to grip prop mesh (preferred) or inscribed cylinder shell."""
    if grip.prop_glb is not None and grip.prop_glb.is_file():
        from storypipe.procedural.spatial_mesh_qc import _glb_arrays, _vtk_distance_fn, vtk_available

        if vtk_available():
            _, array = _glb_arrays(grip.prop_glb)
            dist_mm = _vtk_distance_fn(array(0).astype(float), array(4).reshape(-1, 3))

            def _mesh(pts: np.ndarray) -> np.ndarray:
                return dist_mm(pts.astype(float)) / 1000.0

            return _mesh
    r_m = float(grip.diameter_mm) / 2000.0
    y_min, y_max = grip.y_range_m

    def _cyl(pts: np.ndarray) -> np.ndarray:
        return _cyl_sdf(pts, radius_m=r_m, y_min=y_min, y_max=y_max)

    return _cyl


def _cyl_sdf(pts: np.ndarray, *, radius_m: float, y_min: float, y_max: float) -> np.ndarray:
    r = np.hypot(pts[:, 0], pts[:, 2]) - radius_m
    dy = np.maximum(y_min - pts[:, 1], pts[:, 1] - y_max)
    outside = np.hypot(np.maximum(r, 0.0), np.maximum(dy, 0.0))
    inside = np.minimum(np.maximum(r, dy), 0.0)
    return outside + inside


def _rot_xz(rx: float, rz: float) -> np.ndarray:
    cx, sx = np.cos(rx), np.sin(rx)
    cz, sz = np.cos(rz), np.sin(rz)
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]], dtype=float)
    Rz = np.array([[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]], dtype=float)
    return Rz @ Rx


def _hand_extents_mm(hand: SkinnedHand, pose: dict) -> tuple[float, float]:
    """Return (wrist_local_Z_span_mm, max_wrist_radius_mm) of skinned hand."""
    loc = {b["name"]: {"rotation": b["quaternion"], "translation": b["position"]} for b in pose["bones"]}
    Vp, Wm = hand.skin(loc)
    inv_w = np.linalg.inv(Wm[hand.name["wrist"]])
    Vw = (inv_w[:3, :3] @ Vp.T).T + inv_w[:3, 3]
    z_span_mm = float(Vw[:, 2].max() - Vw[:, 2].min()) * 1000.0
    max_r_mm = float(np.linalg.norm(Vw, axis=1).max()) * 1000.0
    return z_span_mm, max_r_mm


def hard_constraints_allow(*, pen_mm: float, self_intersections: int, pen_cap_mm: float = 2.0) -> bool:
    """Penetration and self-intersection are hard. Extra contacts do not raise the cap."""
    if int(self_intersections) != 0:
        return False
    return float(pen_mm) <= float(pen_cap_mm) + 1e-6


def choose_lower_loss(best_loss: float, best_state: _StateT, trial_loss: float, trial_state: _StateT) -> tuple[float, _StateT]:
    """Keep the better start. A worse alternate start does not replace it."""
    if float(trial_loss) < float(best_loss):
        return float(trial_loss), trial_state
    return float(best_loss), best_state


def reduce_curls(curls: dict[str, float], factor: float = 0.965) -> dict[str, float]:
    """Shrink every curl. The search stops calling this once a step no longer helps."""
    return {name: round(max(0.0, float(value) * float(factor)), 2) for name, value in curls.items()}


def search_continues(stepped: bool) -> bool:
    """A step that does not improve the hard constraints ends the search."""
    return bool(stepped)


def _rotation_of(matrix: np.ndarray) -> np.ndarray:
    """3x3 rotation from a TRS matrix (column-normalized; scale is not a pose variable)."""
    rot = np.array(matrix[:3, :3], dtype=float, copy=True)
    for col in range(3):
        norm = float(np.linalg.norm(rot[:, col]))
        if norm > 1e-12:
            rot[:, col] /= norm
    return rot


def region_quota_floor(value: int | float | str | None) -> int:
    """None means the field was absent. A measured 0 stays 0."""
    return 11 if value is None else int(value)


def _finite_or_missing(value: int | float | str | None, missing: float) -> float:
    """A numeric 0 is a real measurement. None and non-finite values are missing."""
    if value is None:
        return missing
    try:
        number = float(value)
    except (TypeError, ValueError):
        return missing
    if not np.isfinite(number):
        return missing
    return number


def palm_samples_outside_gap_mm(signed_m: np.ndarray) -> float | None:
    """Closest outside palm gap, in mm. All-inside samples are not contact."""
    if signed_m.size == 0:
        return None
    outside = signed_m[signed_m > 1e-6]
    if outside.size:
        return round(float(outside.min() * 1000.0), 3)
    if float(signed_m.min()) >= -1e-4:
        return 0.0
    return None


# Rigid object search: three translations and two wrist-plane rotations. No scale.
RIGID_OBJECT_DOF = ("tx", "ty", "tz", "rx", "rz")
