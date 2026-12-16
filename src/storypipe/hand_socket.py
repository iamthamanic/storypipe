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
    # ``elbow_xy`` and ``wrist_world`` are both in actor/world design space (y down).
    dx, dy = wrist_world[0] - elbow_xy[0], wrist_world[1] - elbow_xy[1]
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


def hand_socket_from_rigmotion_pose(
    res: dict[str, Any],
    *,
    side: str,
    elbow_joint: str,
    wrist_joint: str,
    ref_size_px: float = 38.0,
    scale: float = 1.0,
    depth: float = 0.0,
) -> HandSocket | None:
    """Build a socket from a ``rigmotion.apply_pose`` result (world wrist + joint angle).

    ``local_xy`` is the wrist pivot in joint-local art space; ``world_xy`` / ``wrist_xy`` are
    design-space coordinates after the actor root transform. Returns ``None`` when either
    joint is missing or unpivoted.
    """
    from . import rigmotion as rm

    joints = res.get("joints") or {}
    if elbow_joint not in joints or wrist_joint not in joints:
        return None
    ejm, epv = joints[elbow_joint]
    wjm, wpv = joints[wrist_joint]
    if epv is None or wpv is None:
        return None
    root = res.get("root") or rm.I
    elbow_world = rm.apply(rm.mul(root, ejm), epv[0], epv[1])
    wrist_world = rm.apply(rm.mul(root, wjm), wpv[0], wpv[1])
    orient = rm.matrix_angle(rm.mul(root, wjm))
    # Forearm direction uses world segment (elbow→wrist) for glyph aim consistency.
    return hand_socket_from_joint_solve(
        side=side,
        elbow_xy=elbow_world,
        wrist_local=(float(wpv[0]), float(wpv[1])),
        wrist_world=wrist_world,
        hand_matrix_rot_deg=orient,
        ref_size_px=ref_size_px,
        scale=scale,
        depth=depth,
    )


def hand_socket_for_arm_chain(
    rig: dict,
    angle: str,
    spec: dict,
    *,
    side: str,
    elbow: str,
    wrist: str,
    ref_size_px: float = 38.0,
) -> HandSocket | None:
    """Convenience: pose solve + socket for a three-bone arm chain (Paket 11C / modular rigs)."""
    from .modular_arm_metrics import solve_spec_pose

    res, _ = solve_spec_pose(rig, angle, spec)
    return hand_socket_from_rigmotion_pose(
        res,
        side=side,
        elbow_joint=elbow,
        wrist_joint=wrist,
        ref_size_px=ref_size_px,
    )