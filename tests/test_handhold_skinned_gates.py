"""Gate 2–4 technical tests for Handhold-authority skinned hand path."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from storypipe.errors import StoryPipeError
from storypipe.procedural.handhold_grip import (
    load_validated_grip,
    sample_skinned_clip,
    validate_pose,
    _mat_invert,
    _mat_mul,
    _mat_from_trs,
)
from storypipe.procedural.three_export import JOB_SCHEMA, export_clip_json


def test_validated_grip_loads_and_is_stable():
    g = load_validated_grip(side="right")
    assert g.stable is True
    assert g.handedness == "right"
    assert g.hand_glb.is_file()
    assert g.prop_glb.is_file()
    assert not validate_pose(g.pose)


def test_left_grip_fixture_present():
    g = load_validated_grip(side="left")
    assert g.handedness == "left"
    assert g.stable is True


def test_pose_negative_unstable_fails():
    g = load_validated_grip(side="right")
    bad = dict(g.pose)
    bad["stable"] = False
    errs = validate_pose(bad)
    assert any("stable" in e for e in errs)


def test_pose_negative_bad_quaternion_fails():
    g = load_validated_grip(side="right")
    bad = json.loads(json.dumps(g.pose))
    bad["bones"][0]["quaternion"] = [0, 0, 0, 0]
    errs = validate_pose(bad)
    assert errs


def test_transform_invariant_roundtrip():
    g = load_validated_grip(side="right")
    oih = g.pose["objectInHandBone"]
    t_oih = _mat_from_trs(oih["position"], oih["quaternion"], oih.get("scale", [1, 1, 1]))
    hand = _mat_from_trs([0.01, 0.02, 0.03], [0, 0, 0, 1])
    prop = _mat_mul(hand, t_oih)
    hand2 = _mat_mul(prop, _mat_invert(t_oih))
    for a, b in zip(hand, hand2):
        assert abs(a - b) < 1e-9


def test_clip_phases_and_lift_visible():
    g = load_validated_grip(side="right")
    frames = sample_skinned_clip(g, n_frames=36, fps=24)
    phases = {f["phase"] for f in frames}
    for need in ("approach", "close", "hold", "lift", "rotate", "place", "release"):
        assert need in phases
    hold_ys = [f["prop_world"][13] for f in frames if f["phase"] == "hold"]
    lift_ys = [f["prop_world"][13] for f in frames if f["phase"] == "lift"]
    assert hold_ys and lift_ys
    assert max(lift_ys) - min(hold_ys) >= 0.01


def test_export_rejects_nothing_without_assets(tmp_path, monkeypatch):
    monkeypatch.setenv("STORYPIPE_HAND_ASSETS", str(tmp_path / "missing"))
    with pytest.raises(StoryPipeError) as ei:
        load_validated_grip(side="right")
    assert ei.value.code == "HANDHOLD_GRIP_MISSING"


def test_job_schema_0_2(tmp_path):
    doc = export_clip_json(None, out_path=tmp_path / "j.json", n_frames=12)
    assert doc["schema"] == JOB_SCHEMA
    assert doc["camera"]["fixed_look_at"]
    assert "gripLookAt" not in json.dumps(doc)


def test_assets_sha256_pinned():
    root = Path(__file__).resolve().parents[1]
    sums = (root / "experimental/procedural-hand-three/assets/SHA256SUMS").read_text()
    assert "291790c14f7f88a7f9bd35330c47392ed8e8d395ae6728f4bb7089f1bc1f2b96" in sums
    assert "9d2edeab4cb78ff34c27246ce4e9b7f6106c6b2798c9b06ded43f936e78fe3e9" in sums
