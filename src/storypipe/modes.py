"""Explicit production modes for StoryPipe 0.9.0.

StoryPipe supports two first-class production workflows in a single engine:
  - ``cartoon`` (default): full-frame scripted 2D / hybrid cartoon episodes.
  - ``splitscreen``: dual-region source-media + synchronized cartoon shorts
    (e.g. podcast-to-cartoon workflows such as Podclip -> StoryPipe).

Existing projects/plans that omit ``mode`` keep full backwards compatibility via
automatic inference (``splitscreen`` when split-screen fields are active, else
``cartoon``). Explicit ``mode`` declarations fail closed on invalid names or
conflicting configuration.
"""
from __future__ import annotations

from typing import TypedDict

from .errors import StoryPipeError


class ModeSpec(TypedDict):
    id: str
    label: str
    description: str
    typical_format: dict[str, int]
    requires: list[str]
    optional_features: list[str]
    forbids: list[str]


class ResolvedMode(TypedDict):
    mode: str
    source: str
    spec: ModeSpec


class ModesCatalog(TypedDict):
    default: str
    modes: dict[str, ModeSpec]


MODES: dict[str, ModeSpec] = {
    "cartoon": {
        "id": "cartoon",
        "label": "Cartoon (Full-Frame / Hybrid)",
        "description": (
            "Scripted full-frame 2D or hybrid cartoon production with SVG/PNG rigs, "
            "TTS/Rhubarb dialogue, optional 3D GLB filmsets/plates, procedural hands, "
            "and MotionLib FK poses."
        ),
        "typical_format": {"width": 1080, "height": 1920, "animation_fps": 24, "delivery_fps": 24},
        "requires": ["cast", "blocks"],
        "optional_features": ["models3d", "filmsets", "series_preset", "procedural_hands", "motionlib_fk"],
        "forbids": ["features.splitscreen.enabled=true"],
    },
    "splitscreen": {
        "id": "splitscreen",
        "label": "Split-Screen (Source Media + Cartoon)",
        "description": (
            "Dual-region production pairing original source video/stereo audio with a "
            "synchronized cartoon region (e.g. Podclip podcast-to-cartoon shorts), "
            "speaker-badge captions, painted PNG part trees, detach paths, shimmer, and rhythm."
        ),
        "typical_format": {"width": 1080, "height": 1920, "animation_fps": 25, "delivery_fps": 25},
        "requires": ["layout.regions OR source_edit", "source_media in library manifest (when source_edit used)"],
        "optional_features": ["painted_parts", "detach", "region_camera", "speaker_turns", "encode.phone"],
        "forbids": ["features.splitscreen.enabled=false"],
    },
}

VALID_MODES: tuple[str, ...] = tuple(MODES.keys())


def _splitscreen_flag(project_data: dict) -> bool | None:
    raw = (project_data.get("features") or {}).get("splitscreen")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("enabled"), bool):
        return raw["enabled"]
    return None


def _has_splitscreen_config(project_data: dict, episode: dict | None = None, plan: dict | None = None) -> bool:
    flag = _splitscreen_flag(project_data)
    if flag is True:
        return True
    if (project_data.get("layout") or {}).get("regions"):
        return True
    if episode and episode.get("source_edit"):
        return True
    if plan and (plan.get("source_edit") or plan.get("layout")):
        return True
    return False


def _validate_mode_name(mode: str, source: str) -> str:
    norm = str(mode).strip().lower()
    if norm not in MODES:
        raise StoryPipeError(
            "INVALID_MODE",
            f"unknown mode {mode!r} from {source}; expected one of: {', '.join(VALID_MODES)}",
        )
    return norm


def resolve_mode(
    project,
    episode: dict | None = None,
    plan: dict | None = None,
    cli_mode: str | None = None,
    *,
    strict_requirements: bool = False,
) -> ResolvedMode:
    """Resolve the active production mode with deterministic precedence and fail-closed checks.

    Precedence:
      1. ``cli_mode`` (``--mode`` flag)
      2. ``plan["mode"]`` or ``episode["mode"]``
      3. ``project.data["mode"]``
      4. Backwards-compatible inference from split-screen fields (else ``cartoon``).
    """
    pdata = project.data if hasattr(project, "data") else (project or {})
    explicit: tuple[str, str] | None = None
    if cli_mode is not None:
        explicit = (_validate_mode_name(cli_mode, "cli --mode"), "cli")
    elif plan and plan.get("mode") is not None:
        explicit = (_validate_mode_name(plan["mode"], "plan.mode"), "plan")
    elif episode and episode.get("mode") is not None:
        explicit = (_validate_mode_name(episode["mode"], "episode.mode"), "episode")
    elif pdata.get("mode") is not None:
        explicit = (_validate_mode_name(pdata["mode"], "project.mode"), "project")

    ss_flag = _splitscreen_flag(pdata)
    has_ss = _has_splitscreen_config(pdata, episode, plan)

    if explicit is not None:
        mode, source = explicit
        if mode == "cartoon" and ss_flag is True:
            raise StoryPipeError(
                "MODE_CONFLICT",
                f"mode='cartoon' (from {source}) conflicts with features.splitscreen.enabled=true",
            )
        if mode == "splitscreen":
            if ss_flag is False:
                raise StoryPipeError(
                    "MODE_CONFLICT",
                    f"mode='splitscreen' (from {source}) conflicts with features.splitscreen.enabled=false",
                )
            if strict_requirements and not has_ss:
                raise StoryPipeError(
                    "MODE_REQUIREMENT",
                    "mode='splitscreen' requires layout.regions in storypipe.project.json or source_edit in the plan",
                )
    else:
        if ss_flag is False:
            mode, source = "cartoon", "inferred (features.splitscreen.enabled=false)"
        elif has_ss:
            mode, source = "splitscreen", "inferred (splitscreen config present)"
        else:
            mode, source = "cartoon", "default"

    return {
        "mode": mode,
        "source": source,
        "spec": MODES[mode],
    }


def list_modes() -> ModesCatalog:
    return {
        "default": "cartoon",
        "modes": MODES,
    }
