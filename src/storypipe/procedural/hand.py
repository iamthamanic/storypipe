"""Parametric anatomical hand hierarchy for the procedural PoC.

Clean-room StoryPipe implementation. Functional goals (joint counts, knuckle-first
close, thumb lag, tendon coupling, volume-preserving intent) are derived from public
descriptions of external demos — no foreign source was copied. See
``docs/reports/PROCEDURAL_HAND_LICENSES.md``.

Coordinates: right-handed metres-ish units scaled for SVG art (bottle ~0.12×0.16).
+Y up in model space; SVG render flips Y. Wrist at origin; fingers point +Z; palm −Y.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


FINGER_ORDER = ("thumb", "index", "middle", "ring", "pinky")


@dataclass(frozen=True)
class JointLimit:
    flex_min: float  # radians, 0 = straight
    flex_max: float
    abd_min: float = 0.0
    abd_max: float = 0.0


@dataclass
class Bone:
    name: str
    parent: str | None
    length: float
    radius: float
    limit: JointLimit
    rest_dir: tuple[float, float, float] = (0.0, 0.0, 1.0)  # local +child


@dataclass
class HandProportions:
    """Configurable Katulu-scale proportions (palm + fingers)."""
    palm_width: float = 0.072
    palm_length: float = 0.078
    palm_thickness: float = 0.022
    # lengths: [proximal, intermediate, distal] (thumb: cmc, mcp, ip)
    thumb: tuple[float, float, float] = (0.028, 0.032, 0.024)
    index: tuple[float, float, float] = (0.038, 0.024, 0.018)
    middle: tuple[float, float, float] = (0.042, 0.026, 0.019)
    ring: tuple[float, float, float] = (0.038, 0.024, 0.018)
    pinky: tuple[float, float, float] = (0.030, 0.018, 0.014)
    radii: dict[str, float] = field(default_factory=lambda: {
        "thumb": 0.0095, "index": 0.0075, "middle": 0.0078, "ring": 0.0072, "pinky": 0.0062,
    })
    # lateral spacing of MCP bases across the palm (−x = thumb side for right hand)
    mcp_x: dict[str, float] = field(default_factory=lambda: {
        "thumb": -0.028, "index": -0.022, "middle": -0.005, "ring": 0.012, "pinky": 0.028,
    })
    mcp_y: dict[str, float] = field(default_factory=lambda: {
        "thumb": -0.006, "index": 0.002, "middle": 0.004, "ring": 0.002, "pinky": -0.002,
    })
    mcp_z: dict[str, float] = field(default_factory=lambda: {
        "thumb": 0.012, "index": 0.074, "middle": 0.078, "ring": 0.074, "pinky": 0.066,
    })
    # Provenance for visual review (filled by katulu_rig2())
    source: dict = field(default_factory=dict)

    def wrist_to_middle_tip(self) -> float:
        """Approximate wrist→middle tip length in world metres (rest)."""
        return float(self.mcp_z["middle"]) + float(sum(self.middle))

    @classmethod
    def katulu_rig2(
        cls,
        *,
        hand_length_px: float = 41.25,
        bottle_diameter_px: float = 23.0,
        bottle_diameter_m: float = 0.046,
        series_pin: str = "v2.21.0-candidate",
        series_commit: str = "9f6ae4bbaf98b0e511a2560b8264b824635bd39e",
    ) -> "HandProportions":
        """Katulu actual character proportions from series measurements.

        Sources (private series ``katulu-series-rig2``):
        - ``rig2/sequences/hand_length_check.json`` — ``ref_relaxed`` = 41.25 px
          (measurement pin historically ``v2.12.0-candidate``; series tip
          ``v2.21.0-candidate`` keeps the same L/D ratio).
        - ``library/manifest.json`` ``props.medicine_bottle.views.front.grips.wrap_M``
          — ``diameter_px`` = 23.
        - Hand glyph art: ``library/hd/katulu_hd/hands_r4/open_palm.svg`` /
          ``hold_bottle.svg`` viewBox ``-60 -60 120 120`` with ``scale(1.05)``.

        Scales the anatomical hierarchy so wrist→middle tip / bottle diameter
        matches ``hand_length_px / bottle_diameter_px`` (≈1.793), not a generic stub.
        """
        # Stub hierarchy total (see default field values above)
        stub = cls()
        stub_len = stub.wrist_to_middle_tip()
        target_len = bottle_diameter_m * (hand_length_px / bottle_diameter_px)
        s = target_len / stub_len

        def _t3(v: tuple[float, float, float]) -> tuple[float, float, float]:
            return (v[0] * s, v[1] * s, v[2] * s)

        def _scale_map(m: dict[str, float]) -> dict[str, float]:
            return {k: float(v) * s for k, v in m.items()}

        # Palm width from open_palm silhouette ≈ ±8.75 art px → ~17.5 / 23 * D
        palm_w = bottle_diameter_m * (17.5 / bottle_diameter_px)
        return cls(
            palm_width=palm_w,
            palm_length=stub.palm_length * s,
            palm_thickness=stub.palm_thickness * s,
            thumb=_t3(stub.thumb),
            index=_t3(stub.index),
            middle=_t3(stub.middle),
            ring=_t3(stub.ring),
            pinky=_t3(stub.pinky),
            radii=_scale_map(stub.radii),
            mcp_x=_scale_map(stub.mcp_x),
            mcp_y=_scale_map(stub.mcp_y),
            mcp_z=_scale_map(stub.mcp_z),
            source={
                "kind": "katulu_rig2_series",
                "series_pin_hand_length_check": series_pin,
                "series_git_commit": series_commit,
                "hand_length_px_ref_relaxed": hand_length_px,
                "bottle_diameter_px_wrap_M": bottle_diameter_px,
                "bottle_diameter_m": bottle_diameter_m,
                "wrist_to_middle_tip_m": target_len,
                "scale_from_stub": s,
                "hand_glyph_viewBox": "-60 -60 120 120",
                "hand_glyph_paths": [
                    "library/hd/katulu_hd/hands_r4/open_palm.svg",
                    "library/hd/katulu_hd/hands_r4/hold_bottle.svg",
                ],
                "hand_length_check": "rig2/sequences/hand_length_check.json",
                "grip_meta": "library/manifest.json#props.medicine_bottle.views.front.grips.wrap_M",
            },
        )


def _limits_for(finger: str, joint_i: int) -> JointLimit:
    if finger == "thumb":
        # CMC / MCP / IP — opposition lives mostly in CMC abduction + flex
        table = [
            JointLimit(0.0, 0.9, abd_min=-0.2, abd_max=1.1),
            JointLimit(0.0, 0.95),
            JointLimit(0.0, 1.2),
        ]
    else:
        table = [
            JointLimit(0.0, 1.35, abd_min=-0.25, abd_max=0.25),
            JointLimit(0.0, 1.7),
            JointLimit(0.0, 1.4),
        ]
    return table[joint_i]


def build_bones(props: HandProportions | None = None, *, side: str = "right") -> dict[str, Bone]:
    """Anatomical hierarchy: wrist → palm → per-finger chain. ``side`` mirrors X for left."""
    p = props or HandProportions()
    sx = 1.0 if side == "right" else -1.0
    bones: dict[str, Bone] = {
        "wrist": Bone("wrist", None, 0.0, 0.014, JointLimit(0, 0)),
        "palm": Bone("palm", "wrist", p.palm_length, p.palm_thickness * 0.5, JointLimit(0, 0)),
    }
    for finger in FINGER_ORDER:
        lengths = getattr(p, finger)
        rad = p.radii[finger]
        parent = "palm"
        for i, L in enumerate(lengths):
            name = f"{finger}_{i}"
            bones[name] = Bone(name, parent, float(L), rad * (1.0 - 0.08 * i),
                               _limits_for(finger, i))
            parent = name
    # stash side scale on a sentinel attribute via closure — callers use side_scale()
    bones["_meta_side"] = Bone("_meta_side", None, sx, 0.0, JointLimit(0, 0))  # length stores sx
    return bones


def side_scale(bones: dict[str, Bone]) -> float:
    return float(bones["_meta_side"].length)


def clamp_pose(pose: dict[str, dict[str, float]], bones: dict[str, Bone]) -> dict[str, dict[str, float]]:
    """Clamp flex/abd to joint limits. Fail-closed: unknown joints raise."""
    out = {}
    for name, ch in pose.items():
        if name.startswith("_") or name in ("wrist", "palm"):
            out[name] = dict(ch)
            continue
        if name not in bones:
            raise KeyError(f"unknown joint in pose: {name}")
        lim = bones[name].limit
        flex = max(lim.flex_min, min(lim.flex_max, float(ch.get("flex", 0.0))))
        abd = max(lim.abd_min, min(lim.abd_max, float(ch.get("abd", 0.0))))
        out[name] = {"flex": flex, "abd": abd}
    return out


def open_pose() -> dict[str, dict[str, float]]:
    return {f"{f}_{i}": {"flex": 0.05 if f != "thumb" else 0.15, "abd": 0.0}
            for f in FINGER_ORDER for i in range(3)}


def couple_fingers(pose: dict[str, dict[str, float]], *, strength: float = 0.22) -> dict[str, dict[str, float]]:
    """Tendon-like coupling: neighbours drag a fraction of flex (deterministic)."""
    out = {k: dict(v) for k, v in pose.items()}
    chain = ("index", "middle", "ring", "pinky")
    for i, f in enumerate(chain):
        for j in range(3):
            name = f"{f}_{j}"
            if name not in out:
                continue
            acc = out[name]["flex"]
            n = 1.0
            for di in (-1, 1):
                if 0 <= i + di < len(chain):
                    nb = f"{chain[i + di]}_{j}"
                    if nb in out:
                        acc += strength * out[nb]["flex"]
                        n += strength
            out[name]["flex"] = acc / n
    return out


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
            c, s = math.cos(flex), math.sin(flex)
            # rotate d toward −up about lat
            # d' = c*d + s*(-up_proj) where up_proj perpendicular to lat
            up2 = (lat[1] * d[2] - lat[2] * d[1], lat[2] * d[0] - lat[0] * d[2], lat[0] * d[1] - lat[1] * d[0])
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
