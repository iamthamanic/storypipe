"""Issues #2–#3, #18–#22 — deferred design scaffolding (no produce integration)."""
from __future__ import annotations

import pytest

from storypipe.deferred import (
    DEFERRED_ISSUES,
    AgentOverviewSnapshot,
    CharacterLifeProfile,
    FaceTurnLimits,
    LocomotionProfile,
    deferred_audit_rows,
    validate_deferred_design,
)


def test_deferred_registry_issues_2_3_18_22():
    validate_deferred_design()
    rows = deferred_audit_rows()
    assert len(rows) == len(DEFERRED_ISSUES)
    assert {r["issue"] for r in rows} == {2, 3, 18, 19, 20, 21, 22}


def test_locomotion_profile_stride_and_phase_mode():
    LocomotionProfile("katulu", 40.0, "distance", plant_tolerance_mm=2.0).validate()
    with pytest.raises(ValueError, match="stride"):
        LocomotionProfile("katulu", 0, "frame", plant_tolerance_mm=1.0).validate()
    with pytest.raises(ValueError, match="phase_mode"):
        LocomotionProfile("katulu", 40.0, "physics", plant_tolerance_mm=1.0).validate()


def test_character_life_intensity_bounds():
    CharacterLifeProfile(seed=1, intensity=0.0, channels=("blink",)).validate()
    with pytest.raises(ValueError, match="intensity"):
        CharacterLifeProfile(seed=1, intensity=1.1, channels=()).validate()


def test_agent_overview_snapshot_requires_ids():
    AgentOverviewSnapshot("/proj", "R1", (18,), ("g06",)).validate()
    with pytest.raises(ValueError):
        AgentOverviewSnapshot("", "R1", (), ()).validate()