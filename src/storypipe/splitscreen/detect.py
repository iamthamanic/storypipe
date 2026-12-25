"""Feature detection. Plans and projects that omit the new fields stay on the legacy path."""
from __future__ import annotations


def feature_config(project) -> dict:
    raw = (project.data.get("features") or {}).get("splitscreen")
    if raw is True:
        return {"enabled": True}
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def active(project, episode: dict | None = None, plan: dict | None = None, cli_mode: str | None = None) -> bool:
    from ..modes import resolve_mode
    return resolve_mode(project, episode=episode, plan=plan, cli_mode=cli_mode)["mode"] == "splitscreen"


def cartoon_size(project, layout: dict | None = None) -> tuple[int, int] | None:
    """Cartoon region pixel size when a split layout is configured; otherwise None (full frame)."""
    lay = layout or load_layout_safe(project)
    if not lay:
        return None
    for reg in lay["regions"].values():
        if reg.get("kind") == "cartoon":
            return int(reg["w"]), int(reg["h"])
    return None


def load_layout_safe(project) -> dict | None:
    from .layout import load_layout
    if not (project.data.get("layout") or {}).get("regions"):
        return None
    return load_layout(project)
