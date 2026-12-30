"""Tests for painted_parts engine bridges (Issue #49): exports, 2-bone IK, outfits, mouth_sets/blink/hands."""
from __future__ import annotations

import io
import json
import math
from pathlib import Path

import cairosvg
from PIL import Image

from storypipe.compose import actor_landmarks, anchor_world, compose_svg
from storypipe.library import Library
from storypipe.project import Project
from storypipe.rigmotion import validate_rig
from storypipe.splitscreen.pipeline import region_project
from test_v090_splitscreen import make_split_project


def _solid(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, (*color, 255)).save(path)


def _find(img: Image.Image, color: tuple[int, int, int], tol: int = 35) -> list[tuple[int, int]]:
    px = img.load()
    hits = []
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            if abs(r - color[0]) < tol and abs(g - color[1]) < tol and abs(b - color[2]) < tol:
                hits.append((x, y))
    return hits


def _make_bridge_project(root: Path) -> Path:
    make_split_project(root)
    lib = root / "library"
    # Base & neutral assets
    _solid(lib / "rigs/hero/base.png", (8, 8), (0, 0, 0))
    _solid(lib / "rigs/hero/torso.png", (40, 60), (50, 50, 60))
    _solid(lib / "rigs/hero/torso_labcoat.png", (40, 60), (235, 240, 245))
    _solid(lib / "rigs/hero/cape.png", (64, 50), (180, 30, 180))
    _solid(lib / "rigs/hero/badge.png", (10, 10), (240, 200, 20))
    _solid(lib / "rigs/hero/head.png", (36, 36), (120, 180, 110))
    _solid(lib / "rigs/hero/upper_arm_r.png", (12, 40), (200, 60, 40))
    _solid(lib / "rigs/hero/fore_arm_r.png", (12, 36), (40, 160, 220))
    _solid(lib / "rigs/hero/hand_r.png", (12, 12), (255, 160, 30))
    _solid(lib / "rigs/hero/hand_r_point.png", (12, 12), (255, 40, 200))
    # Eyes (intentionally NO blink to verify fallback to expression/neutral)
    _solid(lib / "rigs/hero/eyes_neutral.png", (12, 6), (250, 250, 200))
    _solid(lib / "rigs/hero/eyes_angry.png", (12, 6), (255, 120, 40))
    # Default mouths + angry mouth set
    for v in "XABCDEFGH":
        _solid(lib / f"rigs/hero/mouth_{v}.png", (12, 6), (30, 30, 30))
    _solid(lib / "rigs/hero/mouth_angry_A.png", (12, 6), (220, 20, 20))
    # Held prop
    _solid(lib / "props/mug.png", (14, 18), (30, 210, 90))

    man = json.loads((lib / "manifest.json").read_text())
    man["rigs"]["hero"] = {
        "species": "human",
        "fang_count": 0,
        "canvas": [0, 0, 200, 260],
        "ground": [100, 240],
        "status": "approved",
        "angles": {
            "front": {
                "base": "rigs/hero/base.png",
                "eyes": {
                    "neutral": "rigs/hero/eyes_neutral.png",
                    "angry": "rigs/hero/eyes_angry.png",
                },
                "mouths": {v: f"rigs/hero/mouth_{v}.png" for v in "XABCDEFGH"},
                "mouth_sets": {
                    "angry": {v: "rigs/hero/mouth_angry_A.png" for v in "XABCDEFGH"},
                },
            }
        },
        "mouth_set_for": {"angry": "angry"},
        "painted_parts": {
            "front": {
                "torso": {"art": "rigs/hero/torso.png", "pivot": [20, 50], "at": [100, 190], "z": 10},
                "badge": {"art": "rigs/hero/badge.png", "pivot": [5, 5], "at": [12, 20], "parent": "torso", "z": 12},
                "head": {"art": "rigs/hero/head.png", "pivot": [18, 32], "at": [20, 2], "parent": "torso", "z": 14},
                "eyes": {"art": "rigs/hero/eyes_neutral.png", "pivot": [6, 3], "at": [18, 14], "parent": "head", "z": 15},
                "mouth": {"art": "rigs/hero/mouth_X.png", "pivot": [6, 3], "at": [18, 26], "parent": "head", "z": 15},
                "upper_arm_r": {"art": "rigs/hero/upper_arm_r.png", "pivot": [6, 4], "at": [36, 12], "parent": "torso", "z": 20},
                "fore_arm_r": {"art": "rigs/hero/fore_arm_r.png", "pivot": [6, 4], "at": [6, 38], "parent": "upper_arm_r", "z": 21},
                "hand_r": {"art": "rigs/hero/hand_r.png", "pivot": [6, 6], "at": [6, 34], "parent": "fore_arm_r", "z": 22},
            }
        },
        "painted_ik_chains": {
            "right_arm": {
                "parts": ["upper_arm_r", "fore_arm_r"],
                "end_part": "hand_r",
                "pole_default": 1,
            }
        },
        "parts": {
            "hand_r": {"point": {"front": "rigs/hero/hand_r_point.png"}},
        },
        "outfits": {
            "labcoat": {
                "status": "approved",
                "views": {
                    "front": {
                        "swap": {"torso": "rigs/hero/torso_labcoat.png", "badge": ""},
                        "add": [
                            {
                                "name": "cape",
                                "art": "rigs/hero/cape.png",
                                "parent": "torso",
                                "pivot": [32, 4],
                                "at": [20, 6],
                                "z": 5,
                            }
                        ],
                    }
                },
            }
        },
        "poses": {
            "neutral": {},
            "arm_raised": {"painted": {"upper_arm_r": {"rot": -90}}},
            "reach": {"ik": {"right_arm": {"target": [150.0, 175.0], "pole": 1, "blend": 1.0}}},
            "reach_half": {"ik": {"right_arm": {"target": [150.0, 175.0], "pole": 1, "blend": 0.5}}},
            "reach_torso_tilted": {
                "painted": {"torso": {"rot": 15}},
                "ik": {"right_arm": {"target": [150.0, 175.0], "pole": 1, "blend": 1.0}},
            },
            "point_pose": {"hands": {"right_hand": "point"}},
        },
    }
    man.setdefault("props", {})["mug"] = {
        "description": "Mug",
        "status": "approved",
        "views": {"front": {"raster": "props/mug.png", "anchor": [7, 9]}},
    }
    (lib / "manifest.json").write_text(json.dumps(man))
    Library(lib).write_index()
    return root


def _compose(
    root: Path,
    *,
    pose: str = "neutral",
    outfit: str | None = None,
    expression: str = "neutral",
    eyes: str | None = None,
    mood: str | None = None,
    viseme: str = "X",
    props: list[dict] | None = None,
    prop_states: dict[str, dict] | None = None,
) -> tuple[str, Image.Image, dict, set[str]]:
    p = Project.load(root)
    lib = Library(p.path("library"), p)
    actor = {
        "instance_id": "h",
        "role": "HOST",
        "rig": "hero",
        "angle": "front",
        "x": 0.5,
        "ground_y": 0.85,
        "scale": 1.0,
        "expression": expression,
        "pose": pose,
        "base": "character/hero/front/base",
        **({"outfit": outfit} if outfit else {}),
    }
    shot = {
        "shot_id": "S",
        "camera": "wide",
        "focus": "h",
        "speaker": "h",
        "background": None,
        "props": props or [],
        "effects": [],
        "actors": [actor],
    }
    st = {
        "frame": 0,
        "props": prop_states or {},
        "actors": [
            {
                "instance_id": "h",
                "viseme": viseme,
                "eyes": eyes or expression,
                "mood": mood or expression,
                "pose": {"from": pose, "to": pose, "w": 1.0},
            }
        ],
    }
    posed: dict = {}
    used: set[str] = set()
    svg = compose_svg(shot, st, {"zoom": 1, "tx": 0, "ty": 0}, region_project(p), lib, used, posed_out=posed)
    png = cairosvg.svg2png(bytestring=svg, output_width=1080, output_height=960)
    return svg, Image.open(io.BytesIO(png)).convert("RGB"), posed["h"], used


def test_validate_rig_allows_painted_pose_keys_without_skeleton(tmp_path: Path) -> None:
    root = _make_bridge_project(tmp_path)
    p = Project.load(root)
    lib = Library(p.path("library"), p)
    hero = lib.manifest["rigs"]["hero"]
    assert validate_rig(hero) == []
    assert lib.validate()["errors"] == []


def test_painted_exports_joints_hands_wrists_and_held_prop(tmp_path: Path) -> None:
    root = _make_bridge_project(tmp_path)
    held = [
        {
            "prop_id": "mug",
            "requested": "mug",
            "asset_id": "prop/mug/front",
            "layout": {"attach": "h", "at": [0, 0], "scale": 1.0, "z": "front"},
        }
    ]
    held_st = {"mug": {"mode": "held", "actor": "h", "anchor": "right_hand", "scale": 1.0}}
    _, img_neutral, info_n, _ = _compose(root, pose="neutral", props=held, prop_states=held_st)
    _, img_up, info_u, _ = _compose(root, pose="arm_raised", props=held, prop_states=held_st)

    res_n = info_n["res"]
    assert "hand_r" in res_n["hands"] and "right_hand" in res_n["hands"]
    assert "hand_r" in res_n["wrists"] and "right_hand" in res_n["wrists"]
    assert "head" in res_n["joints"] and "torso" in res_n["joints"]
    assert res_n["head"] == info_n["painted"]["head"]["matrix"]
    assert res_n["upper"] == info_n["painted"]["torso"]["matrix"]

    aw_n = anchor_world(info_n, "right_hand")
    aw_u = anchor_world(info_u, "right_hand")
    assert aw_n is not None and aw_u is not None
    assert math.hypot(aw_u[0] - aw_n[0], aw_u[1] - aw_n[1]) > 40.0

    lm = actor_landmarks(info_n)
    assert "right_hand" in lm and "hand_r" in lm and "joint:hand_r" in lm

    mug_n = _find(img_neutral, (30, 210, 90))
    mug_u = _find(img_up, (30, 210, 90))
    assert mug_n and mug_u
    cy_n = sum(y for _, y in mug_n) / len(mug_n)
    cy_u = sum(y for _, y in mug_u) / len(mug_u)
    assert abs(cy_u - cy_n) > 55.0


def test_painted_two_bone_arm_ik_and_blend(tmp_path: Path) -> None:
    root = _make_bridge_project(tmp_path)
    target = (150.0, 175.0)
    _, img_fk, info_fk, _ = _compose(root, pose="neutral")
    _, img_ik, info_ik, _ = _compose(root, pose="reach")
    _, _, info_half, _ = _compose(root, pose="reach_half")
    _, _, info_tilt, _ = _compose(root, pose="reach_torso_tilted")

    rep = info_ik["res"]["ik_report"]["right_arm"]
    assert rep["reachable"] is True
    assert rep["residual"] < 0.5
    hand_pw = info_ik["painted"]["hand_r"]["pivot_world"]
    assert math.hypot(hand_pw[0] - target[0], hand_pw[1] - target[1]) < 0.5

    # FK/IK blend=0.5 sits strictly between neutral and full IK
    n_pw = info_fk["painted"]["hand_r"]["pivot_world"]
    h_pw = info_half["painted"]["hand_r"]["pivot_world"]
    assert min(n_pw[1], hand_pw[1]) < h_pw[1] < max(n_pw[1], hand_pw[1])

    # Parent torso rotation (+15°) is accounted for when solving IK
    tilt_pw = info_tilt["painted"]["hand_r"]["pivot_world"]
    assert math.hypot(tilt_pw[0] - target[0], tilt_pw[1] - target[1]) < 0.5

    # Rendered hand pixels actually moved
    px_fk = _find(img_fk, (255, 160, 30))
    px_ik = _find(img_ik, (255, 160, 30))
    assert px_fk and px_ik
    cy_fk = sum(y for _, y in px_fk) / len(px_fk)
    cy_ik = sum(y for _, y in px_ik) / len(px_ik)
    assert abs(cy_ik - cy_fk) > 35.0


def test_painted_outfit_swap_hide_and_add(tmp_path: Path) -> None:
    root = _make_bridge_project(tmp_path)
    _, img_base, info_base, used_base = _compose(root, pose="neutral")
    _, img_lab, info_lab, used_lab = _compose(root, pose="neutral", outfit="labcoat")

    # Base has dark torso + visible badge, no cape
    assert _find(img_base, (240, 200, 20))
    assert not _find(img_base, (180, 30, 180))
    assert info_base["painted"]["badge"]["opacity"] == 1.0
    assert "character/hero/outfit/labcoat/front/torso" not in used_base

    # Labcoat swaps torso color, hides badge, adds cape parented to torso
    assert "character/hero/outfit/labcoat/front/torso" in used_lab
    assert "character/hero/outfit/labcoat/front/cape" in used_lab
    assert info_lab["painted"]["badge"]["opacity"] == 0.0
    assert not _find(img_lab, (240, 200, 20))
    assert _find(img_lab, (235, 240, 245))
    assert _find(img_lab, (180, 30, 180))


def test_painted_emotional_mouth_set_blink_fallback_and_hand_swap(tmp_path: Path) -> None:
    root = _make_bridge_project(tmp_path)
    _, img, _, used = _compose(
        root,
        pose="point_pose",
        expression="angry",
        eyes="blink",
        mood="angry",
        viseme="A",
    )
    assert "character/hero/front/mouthset/angry/A" in used
    assert "character/hero/front/eyes/angry" in used
    assert "character/hero/front/part/hand_r/point" in used
    assert _find(img, (220, 20, 20))
    assert _find(img, (255, 40, 200))
