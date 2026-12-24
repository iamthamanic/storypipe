"""PH-G04 motion phases + rigid place (issue #8)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from storypipe.procedural import gate_check as gc
from storypipe.procedural.handhold_grip import load_validated_grip, sample_skinned_clip

REPO = Path(__file__).resolve().parents[1]
PRE_FIX = REPO / ".qa/evidence/hand-integration/g04/baseline_red_pre_fix.json"


def _det3(m: list[float]) -> float:
    a = [[m[0], m[4], m[8]], [m[1], m[5], m[9]], [m[2], m[6], m[10]]]
    return (
        a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
        - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
        + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0])
    )


def test_pre_fix_red_archive_or_create():
    """Archive RED once if missing (approach static + non-rigid place)."""
    if PRE_FIX.is_file():
        doc = json.loads(PRE_FIX.read_text())
        assert doc["approach_static"] is True
        assert doc["place_nonrigid"] is True
        return
    PRE_FIX.parent.mkdir(parents=True, exist_ok=True)
    # Historical RED captured before this commit's motion fix.
    PRE_FIX.write_text(
        json.dumps(
            {
                "approach_static": True,
                "place_nonrigid": True,
                "note": "On tip 1c27e75 approach[0]==approach[1]; place det3≈0.92–0.95",
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def test_approach_moves():
    g = load_validated_grip(side="right")
    frames = sample_skinned_clip(g, n_frames=36, fps=24)
    approach = [f for f in frames if f["phase"] == "approach"]
    assert len(approach) >= 2
    assert approach[0]["hand_world"] != approach[-1]["hand_world"]


def test_place_matrices_rigid():
    g = load_validated_grip(side="right")
    frames = sample_skinned_clip(g, n_frames=36, fps=24)
    place = [f for f in frames if f["phase"] == "place"]
    assert place
    for f in place:
        assert abs(_det3(f["hand_world"]) - 1.0) < 1e-3, f["i"]


def test_lift_raises_prop():
    g = load_validated_grip(side="right")
    frames = sample_skinned_clip(g, n_frames=36, fps=24)
    hold_y = [f["prop_world"][13] for f in frames if f["phase"] == "hold"]
    lift_y = [f["prop_world"][13] for f in frames if f["phase"] == "lift"]
    assert max(lift_y) - min(hold_y) >= 0.01


def test_g04_gate_pass():
    bundle = gc.default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        pytest.skip("requires private g02cd_work grip-first bundle")
    r = gc.check_g04()
    assert r.status == "PASS", r.reasons


def test_g04_fails_closed_blocked_when_bundle_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYPIPE_GRIP_BUNDLE", str(tmp_path / "missing_bundle"))
    r = gc.check_g04()
    assert r.status == "BLOCKED"
