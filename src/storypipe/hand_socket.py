"""(Paket 11C) Planar hand attachment socket in rig art space.

2D hand glyphs (and later WebXR retargeting) attach through this record — not by
independent absolute transforms. Filled from engine joint solve output.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class HandSocket:
    """Socket on the viewer-left arm chain (character left / screen right)."""

    side: str  # "left" | "right"
    local_xy: tuple[float, float]
    world_xy: tuple[float, float]
    orient_deg: float
    scale: float
    ref_size_px: float
    forearm_dir_deg: float
    wrist_xy: tuple[float, float]
    depth: float  # 2D z-order hint; positive = toward camera in staging

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("local_xy", "world_xy", "wrist_xy"):
            d[k] = [round(d[k][0], 4), round(d[k][1], 4)]
        d["orient_deg"] = round(d["orient_deg"], 4)
        d["forearm_dir_deg"] = round(d["forearm_dir_deg"], 4)
        d["scale"] = round(d["scale"], 6)
        d["ref_size_px"] = round(d["ref_size_px"], 4)
        d["depth"] = round(d["depth"], 4)
        return d


def _dir_deg(dx: float, dy: float) -> float:
    return math.degrees(math.atan2(-dx, dy))


def hand_socket_from_joint_solve(
    *,
    side: str,
    elbow_xy: tuple[float, float],
    wrist_local: tuple[float, float],
    wrist_world: tuple[float, float],
    hand_matrix_rot_deg: float,
    ref_size_px: float = 38.0,
    scale: float = 1.0,
    depth: float = 0.0,
) -> HandSocket:
    dx, dy = wrist_local[0] - elbow_xy[0], wrist_local[1] - elbow_xy[1]
    fore = _dir_deg(dx, dy)
    return HandSocket(
        side=side,
        local_xy=wrist_local,
        world_xy=wrist_world,
        orient_deg=hand_matrix_rot_deg,
        scale=scale,
        ref_size_px=ref_size_px,
        forearm_dir_deg=fore,
        wrist_xy=wrist_world,
        depth=depth,
    )