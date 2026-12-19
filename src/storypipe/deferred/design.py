"""Issues #2–#3, #18–#22 — deferred epic design registry (contracts only, not wired to produce)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DeferredIssue:
    issue: int
    title: str
    priority: str
    feature_slug: str
    contract: str
    depends_on: tuple[int, ...] = ()
    engine_touch: str = ""
    notes: str = ""


DEFERRED_ISSUES: tuple[DeferredIssue, ...] = (
    DeferredIssue(
        2,
        "Context-aware caption & motion graphics (HyperFrames)",
        "P4",
        "hyperframes-caption",
        "storypipe.motion.caption_overlay/0.1",
        (12, 16),
        "timeline.py|render.py|encode",
        "Phase-1 spike: transparent overlay composited via FFmpeg; legacy captions unchanged when disabled",
    ),
    DeferredIssue(
        3,
        "StoryPipe Studio — local multi-series workspace",
        "P4",
        "storypipe-studio",
        "storypipe.studio.workspace/0.1",
        (12, 22),
        "library.py|registry.py|runs.py",
        "Epic deferred; #22 narrows agent-first read-only slice before full UI",
    ),
    DeferredIssue(
        18,
        "Distance-driven locomotion & planted foot",
        "P2",
        "locomotion-foot-plant",
        "storypipe.locomotion.profile/0.1",
        (12, 16, 19),
        "rigmotion.py|ik.py|animqa.py",
        "walk_phase_from_distance + cycles.walk.phase_mode=distance landed; plant/heel channel open",
    ),
    DeferredIssue(
        19,
        "Deterministic character life / idle secondary",
        "P2",
        "character-life-controller",
        "storypipe.secondary.life_profile/0.1",
        (12, 16, 18),
        "timeline.py|rigmotion.py",
        "Layers below explicit actions; seeded blink/breath only when intensity > 0",
    ),
    DeferredIssue(
        20,
        "Artwork-preserving 2.5D face turns",
        "P2",
        "face-turn-expression-deformation",
        "storypipe.face.turn_limits/0.1",
        (12, 16, 17),
        "compose.py|rigmotion.py",
        "Fail closed past rig head_view bounds; viseme timing authoritative",
    ),
    DeferredIssue(
        21,
        "Animation polish — exposure, smear, scene integration",
        "P2",
        "animation-polish-style-profiles",
        "storypipe.style.polish_profile/0.1",
        (12, 16, 2, 15),
        "timeline.py|compose.py|animqa.py",
        "Opt-in profile; legacy exposure unchanged at intensity 0",
    ),
    DeferredIssue(
        22,
        "Agent-first studio overview & evidence",
        "P4",
        "studio-agent-first-overview",
        "storypipe.studio.agent_snapshot/0.1",
        (3, 15),
        "inspect|review|trace.jsonl",
        "Read-only JSON over runs/ + review/current; CLI works with studio absent",
    ),
)


@dataclass(frozen=True, slots=True)
class LocomotionProfile:
    """Planned rig plan extension for #18 (not in CONTRACT.md yet)."""

    rig_id: str
    stride_px: float
    phase_mode: str  # frame | distance
    plant_tolerance_mm: float

    def validate(self) -> None:
        if self.stride_px <= 0:
            raise ValueError("stride_px must be positive")
        if self.phase_mode not in ("frame", "distance"):
            raise ValueError("phase_mode must be frame or distance")
        if self.plant_tolerance_mm < 0:
            raise ValueError("plant_tolerance_mm must be non-negative")


@dataclass(frozen=True, slots=True)
class CharacterLifeProfile:
    """Planned secondary layer for #19."""

    seed: int
    intensity: float  # 0 = legacy identical path
    channels: tuple[str, ...]  # blink, breath, weight_drift, saccade

    def validate(self) -> None:
        if not 0 <= self.intensity <= 1:
            raise ValueError("intensity must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class FaceTurnLimits:
    """Planned head deformation bounds for #20."""

    max_yaw_deg: float
    max_pitch_deg: float
    require_authored_view: bool

    def validate(self) -> None:
        if self.max_yaw_deg < 0 or self.max_pitch_deg < 0:
            raise ValueError("yaw/pitch limits must be non-negative")


@dataclass(frozen=True, slots=True)
class AgentOverviewSnapshot:
    """Planned read model for #22 (file-backed, no DB)."""

    project_root: str
    run_id: str
    issues_partial: tuple[int, ...]
    gates_waiting_human: tuple[str, ...]

    def validate(self) -> None:
        if not self.project_root or not self.run_id:
            raise ValueError("project_root and run_id required")


def deferred_audit_rows() -> list[dict]:
    return [
        {
            "issue": d.issue,
            "title": d.title,
            "priority": d.priority,
            "feature_slug": d.feature_slug,
            "contract": d.contract,
            "depends_on": list(d.depends_on),
            "engine_touch": d.engine_touch,
            "notes": d.notes,
        }
        for d in DEFERRED_ISSUES
    ]


def validate_deferred_design() -> None:
    issues = {d.issue for d in DEFERRED_ISSUES}
    assert issues == {2, 3, 18, 19, 20, 21, 22}
    p2 = {d.issue for d in DEFERRED_ISSUES if d.priority == "P2"}
    p4 = {d.issue for d in DEFERRED_ISSUES if d.priority == "P4"}
    assert p2 == {18, 19, 20, 21}
    assert p4 == {2, 3, 22}