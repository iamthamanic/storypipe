"""Feature detection. Plans and projects that omit the new fields stay on the legacy path."""
from __future__ import annotations


def feature_config(project) -> dict:
    raw = (project.data.get("features") or {}).get("splitscreen")
    if raw is True:
        return {"enabled": True}
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def active(project, episode: dict | None = None, plan: dict | None = None) -> bool:
    cfg = feature_config(project)
    if cfg.get("enabled") is False:
        return False
    if cfg.get("enabled") is True:
        return True
    layout = project.data.get("layout") or {}
    if layout.get("regions"):
        return True
    if episode and episode.get("source_edit"):
        return True
    if plan and (plan.get("source_edit") or plan.get("layout")):
        return True
    return False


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
