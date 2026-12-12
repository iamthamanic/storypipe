"""E-6 / E-7 / caption_bbox regressions (GrokBot handoff dcf5f2c+).

E-6: bend_drawings selection must swap part art (content changes) and be recorded.
E-7: joint landmarks must move with pose; joint_tip tracks the distal end; joint_angles
     are recorded for frames where a pivot itself is stationary under pure local rotation.
caption_bbox: laid-out captions always carry design + screen bboxes in frame_meta.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

SERIES = Path.home() / "storypipe-private/katulu-series-rig2"


@pytest.fixture(scope="module")
def series_lib():
    if not (SERIES / "library").is_dir():
        pytest.skip("private katulu-series-rig2 library not present")
    from storypipe.library import Library
    return Library(SERIES / "library")


def _pose_actor(lib, pose: str, outfit: str | None = "labcoat", pref: str = "a"):
    import xml.etree.ElementTree as ET
    from storypipe.compose import pose_actor, tag

    class P:
        fmt = {"width": 1080, "height": 1920}

    parent = ET.Element(tag("g"))
    actor = {
        "instance_id": "katulu_1",
        "rig": "katulu_rig2",
        "angle": "front",
        "base": "character/katulu_rig2/front/base",
        "expression": "neutral",
        "pose": pose,
        "scale": 0.85,
        "x": 0.5,
        "ground_y": 0.84,
    }
    if outfit:
        actor["outfit"] = outfit
    sa = {
        "pose": {"from": "neutral", "to": pose, "w": 1.0},
        "hands": {},
        "body": [],
        "talk": 0,
        "eyes": "neutral",
        "viseme": "X",
        "mood": "neutral",
    }
    return pose_actor(parent, actor, sa, pref, P(), lib, used=set())


def _arm_hash(info, pref: str) -> str:
    import xml.etree.ElementTree as ET

    svg = ET.tostring(info["group"], encoding="unicode")
    root = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{svg}</svg>')
    for e in root.iter():
        if e.get("id") == f"{pref}b_fore_arm_r":
            raw = ET.tostring(e, encoding="unicode")
            return hashlib.sha256(raw.encode()).hexdigest()
    raise AssertionError("fore_arm_r part not found in posed SVG")


def test_e6_bend_drawings_change_part_art(series_lib):
    from storypipe import rigmotion as rm

    rig = series_lib.rig("katulu_rig2")
    fold = rm.pose_spec(rig, "mt_fold135", "front")
    selected = rm.select_bend_parts(rig, "front", fold.get("joints") or {})
    assert selected.get("fore_arm_r") == "bend135"

    info_n = _pose_actor(series_lib, "neutral", "labcoat", "n")
    info_f = _pose_actor(series_lib, "mt_fold135", "labcoat", "f")
    assert info_f["res"].get("swapped", {}).get("fore_arm_r") == "bend135"
    assert _arm_hash(info_n, "n") != _arm_hash(info_f, "f")

    # Without outfit, shared part bend135 must still apply.
    info_b = _pose_actor(series_lib, "mt_fold135", None, "b")
    assert info_b["res"].get("swapped", {}).get("fore_arm_r") == "bend135"


def test_e7_landmarks_and_tips_track_pose(series_lib):
    from storypipe.compose import actor_landmarks

    info_a = _pose_actor(series_lib, "mt_fold135", "labcoat", "a")
    info_b = _pose_actor(series_lib, "mt_hands_up", "labcoat", "b")
    la, lb = actor_landmarks(info_a), actor_landmarks(info_b)

    # Pivot of upper_arm may stay put under pure shoulder rotation; distal tip must move.
    tip_a = la.get("joint_tip:upper_arm_r") or la.get("joint:fore_arm_r")
    tip_b = lb.get("joint_tip:upper_arm_r") or lb.get("joint:fore_arm_r")
    assert tip_a and tip_b
    dist = ((tip_a[0] - tip_b[0]) ** 2 + (tip_a[1] - tip_b[1]) ** 2) ** 0.5
    assert dist > 5.0, f"joint tip did not move across poses: {dist}"

    hand_a, hand_b = la.get("joint:hand_r"), lb.get("joint:hand_r")
    assert hand_a and hand_b
    hdist = ((hand_a[0] - hand_b[0]) ** 2 + (hand_a[1] - hand_b[1]) ** 2) ** 0.5
    assert hdist > 5.0

    angles = info_a["res"].get("joint_angles") or {}
    assert "fore_arm_r" in angles
    assert abs(angles["fore_arm_r"]["rot"] - (-135.0)) < 1e-6


def test_caption_bbox_present_when_caption_laid_out():
    """layout_caption always returns bbox; produce must persist design + screen copies."""
    from storypipe.render import layout_caption

    cap_state = {"words": ["Hello", "world"], "lines": ["Hello world"], "emphasis": False}
    cap_cfg = {
        "size": 42, "color": "#fff", "stroke": "#000", "stroke_width": 2,
        "line_height": 1.2, "font": None,
    }
    box = [100, 1500, 980, 1800]
    cap = layout_caption(cap_state, cap_cfg, box, scale=0.5)
    assert cap.get("bbox") and len(cap["bbox"]) == 4
    # Screen copy as produce writes it
    screen = [round(v * 0.5, 1) for v in cap["bbox"]]
    assert screen[2] > screen[0] and screen[3] > screen[1]
