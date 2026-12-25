"""Issue #16 — Cel Studio (CartoonAI) symbol → StoryPipe issue map (cleanroom audit only)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CelReference:
    symbol: str
    upstream_file: str
    storypipe_issue: int
    adoption: str
    notes: str = ""


ISSUE16_REFERENCES: tuple[CelReference, ...] = (
    CelReference(
        "draw_hose(..., merge=True, extend=True)",
        "celstudio/v2/puppet.py",
        17,
        "cleanroom",
        "Shoulder merge + cuff overlap; engine hook cel_sleeve_hose",
    ),
    CelReference("limb_curve(a, b, bend)", "celstudio/v2/puppet.py", 17, "cleanroom", "Bezier sleeve vs polyline stroke"),
    CelReference("head_plate(rig, turn, tilt)", "celstudio/v2/puppet.py", 20, "defer", "StoryPipe multi-SVG views"),
    CelReference("Take.walk(cycle, stride)", "celstudio/v2/direct.py", 18, "reference", "Distance-driven phase; walk_phase module"),
    CelReference("Take.drift() / idle micro-motion", "celstudio/v2/direct.py", 19, "defer", "Map to blocks[].actions idle clips"),
    CelReference("style.boil / style.smear", "docs/en/ENGINE.md", 21, "defer", "Exposure/smear polish channel"),
    CelReference("strip.py motion strips", "work/v3/strip.py", 10, "reference", "QA filmstrip evidence per joint phase"),
)


def issue16_audit_rows() -> list[dict]:
    return [
        {
            "symbol": r.symbol,
            "upstream_file": r.upstream_file,
            "storypipe_issue": r.storypipe_issue,
            "adoption": r.adoption,
            "notes": r.notes,
        }
        for r in ISSUE16_REFERENCES
    ]


def validate_issue16_audit() -> None:
    issues = {r.storypipe_issue for r in ISSUE16_REFERENCES}
    assert len(ISSUE16_REFERENCES) >= 7
    assert 16 not in issues  # audit doc only; ports land on child issues
    assert 17 in issues and 18 in issues