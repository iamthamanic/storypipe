"""Issue #16 — Cel reference audit registry + #18 distance walk phase hook."""
from __future__ import annotations

from storypipe.cel.audit import ISSUE16_REFERENCES, issue16_audit_rows, validate_issue16_audit
from storypipe.cel.walk_phase import walk_phase_from_distance
from storypipe.rigmotion import motion


def test_issue16_audit_registry_complete():
    validate_issue16_audit()
    rows = issue16_audit_rows()
    assert len(rows) == len(ISSUE16_REFERENCES)
    walk = next(r for r in ISSUE16_REFERENCES if "Take.walk" in r.symbol)
    assert walk.storypipe_issue == 18
    assert walk.adoption == "reference"


def test_walk_phase_from_distance_stride_locked():
    assert walk_phase_from_distance(0, stride_px=40, variants=2) == 0
    assert walk_phase_from_distance(39.9, stride_px=40, variants=2) == 0
    assert walk_phase_from_distance(40, stride_px=40, variants=2) == 1
    assert walk_phase_from_distance(80, stride_px=40, variants=2) == 0


def test_rigmotion_stepped_distance_phase_mode():
    events = [
        {"channel": "body", "value": "walk", "t": 6, "dur": 12, "intensity": 1.0, "done": False},
    ]
    out = motion(
        events,
        facing=1,
        walk_cfg={
            "travel": "stepped",
            "stride_px": 40,
            "phase_frames": 3,
            "phase_mode": "distance",
            "cycle_variants": 2,
        },
    )
    assert out["dx"] == 80.0
    assert out["walk_phase"] == walk_phase_from_distance(80, stride_px=40, variants=2)