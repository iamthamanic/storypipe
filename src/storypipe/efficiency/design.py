"""Issue #13–#15 — efficiency epic design registry (scaffolding, not wired to produce)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EfficiencyIssue:
    issue: int
    title: str
    stage: str
    contract: str
    depends_on: tuple[int, ...] = ()
    notes: str = ""


EFFICIENCY_ISSUES: tuple[EfficiencyIssue, ...] = (
    EfficiencyIssue(
        13,
        "Partial rerender + shot splice",
        "encode|mix",
        "storypipe.rerender.shot_splice/0.1",
        (),
        "Reuse parent frame/mix segments for unchanged shots; splice only forced shot ranges",
    ),
    EfficiencyIssue(
        14,
        "Draft preview render mode",
        "render|encode",
        "storypipe.produce.preview_tier/0.1",
        (13,),
        "Half-res + skip secondary mix layers; distinct from asset `preview` and plan --preview",
    ),
    EfficiencyIssue(
        15,
        "Efficiency & reuse epic",
        "trace|cache",
        "storypipe.efficiency.run_report/0.1",
        (13, 14),
        "Content-addressed reuse counters in run trace; no LLM token path",
    ),
)


@dataclass(frozen=True, slots=True)
class ShotSplicePlan:
    """Planned inputs for #13 rerender lineage splice (not implemented)."""

    parent_run_id: str
    child_run_id: str
    forced_shots: tuple[str, ...]
    reuse_shots: tuple[str, ...]

    def validate(self) -> None:
        if not self.parent_run_id or not self.child_run_id:
            raise ValueError("run ids required")
        overlap = set(self.forced_shots) & set(self.reuse_shots)
        if overlap:
            raise ValueError(f"shot cannot be both forced and reused: {sorted(overlap)}")


@dataclass(frozen=True, slots=True)
class DraftPreviewTier:
    """Planned quality tier for #14 (maps to future produce flag)."""

    name: str
    scale: float
    skip_mix_bed: bool

    def validate(self) -> None:
        if not 0 < self.scale <= 1.0:
            raise ValueError("scale must be in (0, 1]")


def efficiency_audit_rows() -> list[dict]:
    return [
        {
            "issue": e.issue,
            "title": e.title,
            "stage": e.stage,
            "contract": e.contract,
            "depends_on": list(e.depends_on),
            "notes": e.notes,
        }
        for e in EFFICIENCY_ISSUES
    ]


def validate_efficiency_design() -> None:
    issues = {e.issue for e in EFFICIENCY_ISSUES}
    assert issues == {13, 14, 15}
    assert all(e.issue == 15 or e.contract for e in EFFICIENCY_ISSUES)