"""E-5: walk vertical limits — document what the engine does; no expansion."""
from __future__ import annotations

from storypipe.rigmotion import motion


def test_e5_continuous_walk_has_only_mild_synthetic_bob():
    """Legacy continuous walk: planar travel + small |sin| bob (≤3 px intensity 1)."""
    events = [
        {"channel": "body", "value": "walk", "t": 3, "dur": 12, "intensity": 1.0, "done": False},
    ]
    out = motion(events, facing=1, walk_cfg={"phase_frames": 3})
    assert out["dx"] != 0
    # Mild synthetic bob only — not a measured hip/foot vertical plant channel.
    assert abs(out.get("dy", 0.0)) <= 3.0 + 1e-6
    assert out.get("walk_phase") is not None


def test_e5_stepped_walk_has_no_vertical_bob():
    """Stepped stride-locked walk advances by stride_px only — no dy from walk."""
    events = [
        {"channel": "body", "value": "walk", "t": 6, "dur": 12, "intensity": 1.0, "done": False},
    ]
    out = motion(
        events, facing=1,
        walk_cfg={"travel": "stepped", "stride_px": 40, "phase_frames": 3},
    )
    assert out["dx"] != 0
    assert abs(out.get("dy", 0.0)) < 1e-9
