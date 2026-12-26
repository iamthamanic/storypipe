"""Hand forward kinematics, Rodrigues rotation, and fingertip positions."""
from __future__ import annotations

import math
from dataclasses import dataclass
from .rig import Bone, FINGER_ORDER, HandProportions, clamp_pose, side_scale


@dataclass
class JointWorld:
    name: str
    origin: tuple[float, float, float]
    tip: tuple[float, float, float]
    radius: float


def _rot_y(v, a):
    c, s = math.cos(a), math.sin(a)
    x, y, z = v
    return (c * x + s * z, y, -s * x + c * z)


def _rot_x(v, a):
    c, s = math.cos(a), math.sin(a)
    x, y, z = v
    return (x, c * y - s * z, s * y + c * z)


def fk(bones: dict[str, Bone], pose: dict[str, dict[str, float]], props: HandProportions | None = None,
       *, wrist_xyz=(0.0, 0.0, 0.0), wrist_yaw=0.0, wrist_pitch=0.0, wrist_roll=0.0) -> list[JointWorld]:
    """Forward kinematics → world capsules (origin→tip) per bone segment."""
    p = props or HandProportions()
    sx = side_scale(bones)
    pose = clamp_pose(pose, bones)
    # wrist frame
    def apply_wrist(v):
        x, y, z = v
        x *= sx
        v = _rot_x((x, y, z), wrist_pitch)
        v = _rot_y(v, wrist_yaw)
        # roll about local Z (finger axis after yaw/pitch approx via x)
        c, s = math.cos(wrist_roll), math.sin(wrist_roll)
        x, y, z = v
        v = (c * x - s * y, s * x + c * y, z)
        return (wrist_xyz[0] + v[0], wrist_xyz[1] + v[1], wrist_xyz[2] + v[2])

    out: list[JointWorld] = []
    # palm as a slab from wrist toward +Z
    palm_o = apply_wrist((0.0, 0.0, 0.0))
    palm_t = apply_wrist((0.0, 0.0, p.palm_length * 0.55))
    out.append(JointWorld("palm", palm_o, palm_t, p.palm_thickness * 0.45))

    for finger in FINGER_ORDER:
        # base of chain in wrist/palm space
        bx = p.mcp_x[finger] * sx
        by = p.mcp_y[finger]
        bz = p.mcp_z[finger]
        # thumb opposition: rest points more across the palm (+X for right) and up
        if finger == "thumb":
            # CMC flex + abd from pose
            ch0 = pose.get("thumb_0", {"flex": 0.2, "abd": 0.7})
            # direction after opposition: toward fingers (+Z) and across (+X)
            dir0 = (math.sin(ch0["abd"]), -0.25 + 0.15 * ch0["flex"], math.cos(ch0["abd"] * 0.55))
        else:
            abd = pose.get(f"{finger}_0", {}).get("abd", 0.0)
            dir0 = (math.sin(abd), 0.0, math.cos(abd))
        # normalize
        n = math.sqrt(dir0[0] ** 2 + dir0[1] ** 2 + dir0[2] ** 2) or 1.0
        d = (dir0[0] / n, dir0[1] / n, dir0[2] / n)
        cur = (bx, by, bz)
        for i in range(3):
            name = f"{finger}_{i}"
            b = bones[name]
            ch = pose.get(name, {"flex": 0.0, "abd": 0.0})
            # bend flex toward −Y (into palm curl) in a plane spanned by d and up
            # rotate d around local X (lateral) by flex
            # build orthonormal basis: d, lateral = up×d, up'
            up = (0.0, 1.0, 0.0)
            lat = (up[1] * d[2] - up[2] * d[1], up[2] * d[0] - up[0] * d[2], up[0] * d[1] - up[1] * d[0])
            ln = math.sqrt(lat[0] ** 2 + lat[1] ** 2 + lat[2] ** 2) or 1.0
            lat = (lat[0] / ln, lat[1] / ln, lat[2] / ln)
            # for thumb after CMC, flex curls around a different axis (toward fingers)
            flex = ch["flex"]
            if finger == "thumb" and i == 0:
                # already baked into dir0; keep slight extra
                flex = flex * 0.35
            # rotate d toward −up about lat
            # d' = c*d + s*(-up_proj) where up_proj perpendicular to lat
            # actually rotate d around lat by +flex toward palm (−Y): use Rodrigues
            d = _rodrigues(d, lat, flex if finger != "thumb" or i > 0 else ch["flex"] * 0.5)
            tip = (cur[0] + d[0] * b.length, cur[1] + d[1] * b.length, cur[2] + d[2] * b.length)
            wo = apply_wrist(cur)
            wt = apply_wrist(tip)
            out.append(JointWorld(name, wo, wt, b.radius))
            cur = tip
    return out


def _rodrigues(v, k, angle):
    c, s = math.cos(angle), math.sin(angle)
    # k unit assumed
    cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    dot = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
    return (
        v[0] * c + cross[0] * s + k[0] * dot * (1 - c),
        v[1] * c + cross[1] * s + k[1] * dot * (1 - c),
        v[2] * c + cross[2] * s + k[2] * dot * (1 - c),
    )


def finger_tips(joints: list[JointWorld]) -> dict[str, tuple[float, float, float]]:
    tips = {}
    for j in joints:
        if j.name.endswith("_2"):
            tips[j.name.split("_", 1)[0]] = j.tip
    return tips
