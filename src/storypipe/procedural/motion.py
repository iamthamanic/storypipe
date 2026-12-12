"""Motion interpolation for grab / lift / rotate / place / release.

Separated from grasp calculation and from rendering. Deterministic easing.
Phases map to StoryPipe prop verbs conceptually (hold / place / release) without
wiring into ``interact.py`` yet.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .grasp import GraspCandidate
from .hand import open_pose
from .object import CylinderObject, KATULU_MEDICINE_BOTTLE


def _smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp3(a, b, t):
    return tuple(_lerp(a[i], b[i], t) for i in range(3))


@dataclass(frozen=True)
class PhaseWindow:
    name: str
    t0: float  # 0..1 of full clip
    t1: float


DEFAULT_PHASES = (
    PhaseWindow("approach", 0.00, 0.18),
    PhaseWindow("close", 0.18, 0.32),
    PhaseWindow("hold", 0.32, 0.40),
    PhaseWindow("lift", 0.40, 0.55),
    PhaseWindow("rotate", 0.55, 0.70),
    PhaseWindow("place", 0.70, 0.88),
    PhaseWindow("release", 0.88, 1.00),
)


@dataclass
class FrameState:
    phase: str
    t_global: float
    wrist_xyz: tuple[float, float, float]
    wrist_yaw: float
    wrist_pitch: float
    wrist_roll: float
    pose: dict
    bottle_xyz: tuple[float, float, float]
    bottle_yaw: float
    linked: bool  # stable hand–object link while holding


def _phase_at(t: float, phases=DEFAULT_PHASES) -> tuple[str, float]:
    for p in phases:
        if t <= p.t1 or p is phases[-1]:
            local = 0.0 if p.t1 == p.t0 else (t - p.t0) / (p.t1 - p.t0)
            return p.name, _smooth(max(0.0, min(1.0, local)))
    return phases[-1].name, 1.0


def _blend_pose(a: dict, b: dict, w: float) -> dict:
    keys = set(a) | set(b)
    out = {}
    for k in keys:
        ca = a.get(k, {"flex": 0.0, "abd": 0.0})
        cb = b.get(k, {"flex": 0.0, "abd": 0.0})
        out[k] = {
            "flex": _lerp(ca.get("flex", 0.0), cb.get("flex", 0.0), w),
            "abd": _lerp(ca.get("abd", 0.0), cb.get("abd", 0.0), w),
        }
    return out


def sample_clip(grasp: GraspCandidate, *, n_frames: int = 48, fps: int = 24,
                obj: CylinderObject | None = None, lift_y: float = 0.055,
                place_xyz: tuple[float, float, float] | None = None,
                rotate_yaw: float = math.radians(55),
                side: str = "right") -> list[FrameState]:
    """Build a deterministic grab→release clip around ``grasp``."""
    obj = obj or KATULU_MEDICINE_BOTTLE
    place = place_xyz or (0.04, -0.02, 0.02)
    open_p = open_pose()
    hold_p = grasp.pose
    # approach wrist: further out on same ray
    gx, gy, gz = grasp.wrist_xyz
    cx, _, cz = obj.center
    away = math.hypot(gx - cx, gz - cz) or 1.0
    nx, nz = (gx - cx) / away, (gz - cz) / away
    approach_wrist = (cx + nx * (away + 0.06), gy + 0.02, cz + nz * (away + 0.06))

    frames: list[FrameState] = []
    bottle0 = obj.center
    for i in range(n_frames):
        t = i / max(1, n_frames - 1)
        phase, u = _phase_at(t)
        linked = False
        bottle = bottle0
        bottle_yaw = 0.0
        if phase == "approach":
            wrist = _lerp3(approach_wrist, grasp.wrist_xyz, u)
            pose = open_p
            wy, wp, wr = grasp.wrist_yaw, grasp.wrist_pitch, grasp.wrist_roll
        elif phase == "close":
            wrist = grasp.wrist_xyz
            pose = _blend_pose(open_p, hold_p, u)
            wy, wp, wr = grasp.wrist_yaw, grasp.wrist_pitch, grasp.wrist_roll
        elif phase == "hold":
            wrist = grasp.wrist_xyz
            pose = hold_p
            wy, wp, wr = grasp.wrist_yaw, grasp.wrist_pitch, grasp.wrist_roll
            linked = True
        elif phase == "lift":
            linked = True
            off = (0.0, lift_y * u, 0.0)
            wrist = (grasp.wrist_xyz[0] + off[0], grasp.wrist_xyz[1] + off[1], grasp.wrist_xyz[2] + off[2])
            bottle = (bottle0[0] + off[0], bottle0[1] + off[1], bottle0[2] + off[2])
            pose = hold_p
            wy, wp, wr = grasp.wrist_yaw, grasp.wrist_pitch, grasp.wrist_roll
        elif phase == "rotate":
            linked = True
            off = (0.0, lift_y, 0.0)
            bottle_yaw = rotate_yaw * u
            # orbit wrist with bottle about vertical through bottle0 xz
            ca, sa = math.cos(bottle_yaw), math.sin(bottle_yaw)
            rx = grasp.wrist_xyz[0] - bottle0[0]
            rz = grasp.wrist_xyz[2] - bottle0[2]
            wrist = (
                bottle0[0] + ca * rx - sa * rz,
                grasp.wrist_xyz[1] + off[1],
                bottle0[2] + sa * rx + ca * rz,
            )
            bottle = (bottle0[0], bottle0[1] + off[1], bottle0[2])
            pose = hold_p
            wy = grasp.wrist_yaw + bottle_yaw
            wp, wr = grasp.wrist_pitch, grasp.wrist_roll
        elif phase == "place":
            linked = True
            start_w = (
                bottle0[0] + math.cos(rotate_yaw) * (grasp.wrist_xyz[0] - bottle0[0])
                - math.sin(rotate_yaw) * (grasp.wrist_xyz[2] - bottle0[2]),
                grasp.wrist_xyz[1] + lift_y,
                bottle0[2] + math.sin(rotate_yaw) * (grasp.wrist_xyz[0] - bottle0[0])
                + math.cos(rotate_yaw) * (grasp.wrist_xyz[2] - bottle0[2]),
            )
            # place bottle at place; wrist keeps relative offset from grasp
            rel = (
                grasp.wrist_xyz[0] - bottle0[0],
                grasp.wrist_xyz[1] - bottle0[1],
                grasp.wrist_xyz[2] - bottle0[2],
            )
            ca, sa = math.cos(rotate_yaw), math.sin(rotate_yaw)
            rel_r = (ca * rel[0] - sa * rel[2], rel[1], sa * rel[0] + ca * rel[2])
            end_bottle = place
            end_w = (place[0] + rel_r[0], place[1] + rel_r[1], place[2] + rel_r[2])
            start_b = (bottle0[0], bottle0[1] + lift_y, bottle0[2])
            wrist = _lerp3(start_w, end_w, u)
            bottle = _lerp3(start_b, end_bottle, u)
            bottle_yaw = rotate_yaw
            pose = hold_p
            wy = grasp.wrist_yaw + rotate_yaw
            wp, wr = grasp.wrist_pitch, grasp.wrist_roll
        else:  # release
            rel = (
                grasp.wrist_xyz[0] - bottle0[0],
                grasp.wrist_xyz[1] - bottle0[1],
                grasp.wrist_xyz[2] - bottle0[2],
            )
            ca, sa = math.cos(rotate_yaw), math.sin(rotate_yaw)
            rel_r = (ca * rel[0] - sa * rel[2], rel[1], sa * rel[0] + ca * rel[2])
            hold_w = (place[0] + rel_r[0], place[1] + rel_r[1], place[2] + rel_r[2])
            retreat = (hold_w[0] + 0.05 * ca, hold_w[1] + 0.01, hold_w[2] + 0.05 * sa)
            wrist = _lerp3(hold_w, retreat, u)
            bottle = place
            bottle_yaw = rotate_yaw
            pose = _blend_pose(hold_p, open_p, u)
            wy = grasp.wrist_yaw + rotate_yaw
            wp, wr = grasp.wrist_pitch, grasp.wrist_roll
            linked = False
        frames.append(FrameState(
            phase=phase, t_global=t, wrist_xyz=wrist, wrist_yaw=wy, wrist_pitch=wp,
            wrist_roll=wr, pose=pose, bottle_xyz=bottle, bottle_yaw=bottle_yaw, linked=linked,
        ))
    return frames


def assert_no_slip(frames: list[FrameState], grasp: GraspCandidate, obj: CylinderObject,
                   *, tol: float = 0.004) -> list[str]:
    """While linked, bottle–wrist relative offset must stay stable (rotated)."""
    issues = []
    # rest relative in bottle frame at grasp
    rel0 = (
        grasp.wrist_xyz[0] - obj.center[0],
        grasp.wrist_xyz[1] - obj.center[1],
        grasp.wrist_xyz[2] - obj.center[2],
    )
    for i, f in enumerate(frames):
        if not f.linked:
            continue
        ca, sa = math.cos(f.bottle_yaw), math.sin(f.bottle_yaw)
        exp = (
            f.bottle_xyz[0] + ca * rel0[0] - sa * rel0[2],
            f.bottle_xyz[1] + rel0[1],
            f.bottle_xyz[2] + sa * rel0[0] + ca * rel0[2],
        )
        err = math.sqrt(sum((f.wrist_xyz[j] - exp[j]) ** 2 for j in range(3)))
        if err > tol:
            issues.append(f"frame {i} phase={f.phase} slip={err:.4f}>{tol}")
    return issues
