"""15-region power-grip contact metrics for G02v2 / G06 Agent C (issue #6).

Counts reusable grasp-zone bone regions within the 2 mm contact shell and palm
clearance without prop-specific hardcodes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Canonical 15-bone regions (grip-first design contract; not Handhold segment count).
REGION_BONES_15: tuple[str, ...] = (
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

CONTACT_SHELL_MM = 2.0
# Briefing comparison target (not a loosened gate); G02 contract remains 2 mm shell.
TARGET_REGIONS_WITHIN_SHELL = 11
TARGET_PALM_MAX_GAP_MM = 2.0


@dataclass(frozen=True)
class PowerGripQualityTargets:
    min_regions_within_shell: int = TARGET_REGIONS_WITHIN_SHELL
    max_palm_outside_gap_mm: float = TARGET_PALM_MAX_GAP_MM
    contact_shell_mm: float = CONTACT_SHELL_MM


def regions_15_from_signed_sdf_mm(sdf_mm_by_bone: dict[str, float]) -> dict[str, dict[str, float | int | None]]:
    out: dict[str, dict[str, float | int | None]] = {}
    for bone in REGION_BONES_15:
        v = sdf_mm_by_bone.get(bone)
        if v is None:
            out[bone] = {"vertex_count": 0, "min_signed_mm": None, "min_abs_mm": None}
        else:
            out[bone] = {
                "vertex_count": 1,
                "min_signed_mm": round(float(v), 3),
                "min_abs_mm": round(abs(float(v)), 3),
            }
    return out


def count_regions_within_shell(
    regions_15: dict[str, dict[str, Any]],
    *,
    shell_mm: float = CONTACT_SHELL_MM,
) -> int:
    hits = 0
    for bone in REGION_BONES_15:
        row = regions_15.get(bone) or {}
        gap = row.get("min_abs_mm")
        if gap is not None and float(gap) <= shell_mm + 1e-9:
            hits += 1
    return hits


def palm_max_outside_gap_mm(metrics: dict[str, Any]) -> float | None:
    """Largest palm/metacarpal gap to prop shell (positive SDF = outside)."""
    if "palm_max_outside_gap_mm" in metrics:
        return float(metrics["palm_max_outside_gap_mm"])
    signed = metrics.get("palm_min_signed_mm")
    if signed is None:
        return None
    # Legacy metric: palm_min_signed_mm is min signed SDF on palm verts (outside → positive).
    return max(0.0, float(signed))


def evaluate_power_grip_quality(
    metrics: dict[str, Any],
    *,
    targets: PowerGripQualityTargets | None = None,
) -> list[str]:
    """Return human-readable FAIL reasons; empty list means targets met."""
    t = targets or PowerGripQualityTargets()
    reasons: list[str] = []
    regions = metrics.get("regions_15")
    if not isinstance(regions, dict):
        reasons.append("missing regions_15 map")
        return reasons
    n = count_regions_within_shell(regions, shell_mm=t.contact_shell_mm)
    if n < t.min_regions_within_shell:
        reasons.append(f"regions within {t.contact_shell_mm}mm: {n}/{len(REGION_BONES_15)} < {t.min_regions_within_shell}")
    palm_gap = palm_max_outside_gap_mm(metrics)
    if palm_gap is None:
        reasons.append("missing palm gap metric")
    elif palm_gap > t.max_palm_outside_gap_mm + 1e-9:
        reasons.append(f"palm outside gap {palm_gap:.3f}mm > {t.max_palm_outside_gap_mm}mm")
    pen = metrics.get("all_hand_max_penetration_mm")
    if pen is not None and float(pen) > t.contact_shell_mm + 1e-9:
        reasons.append(f"max penetration {pen}mm > {t.contact_shell_mm}mm")
    return reasons