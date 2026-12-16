"""Distance-driven walk drawing index (#18 behavioral stub; traced from issue #16 audit)."""
from __future__ import annotations


def walk_phase_from_distance(
    distance_px: float,
    *,
    stride_px: float,
    variants: int = 2,
) -> int:
    """Map horizontal travel to a walk-cycle variant index (Cel Take.walk phase driver).

    Opt-in via rig ``cycles.walk.phase_mode: distance`` (see rigmotion.motion).
    """
    if variants <= 0:
        return 0
    if stride_px <= 0:
        return 0
    strides = max(0.0, abs(float(distance_px))) / float(stride_px)
    return int(strides) % variants