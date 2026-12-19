"""Issues #13–#15 — efficiency design scaffolding (no produce integration)."""
from __future__ import annotations

import pytest

from storypipe.efficiency import (
    DraftPreviewTier,
    EFFICIENCY_ISSUES,
    ShotSplicePlan,
    efficiency_audit_rows,
    validate_efficiency_design,
)


def test_efficiency_registry_issues_13_15():
    validate_efficiency_design()
    rows = efficiency_audit_rows()
    assert len(rows) == len(EFFICIENCY_ISSUES)
    assert {r["issue"] for r in rows} == {13, 14, 15}
    epic = next(r for r in rows if r["issue"] == 15)
    assert 13 in epic["depends_on"] and 14 in epic["depends_on"]


def test_shot_splice_plan_rejects_overlap():
    plan = ShotSplicePlan("parent", "child", ("s1",), ("s2",))
    plan.validate()
    bad = ShotSplicePlan("parent", "child", ("s1",), ("s1",))
    with pytest.raises(ValueError, match="forced and reused"):
        bad.validate()


def test_draft_preview_tier_scale_bounds():
    DraftPreviewTier("draft", 0.5, skip_mix_bed=True).validate()
    with pytest.raises(ValueError):
        DraftPreviewTier("bad", 1.5, skip_mix_bed=False).validate()