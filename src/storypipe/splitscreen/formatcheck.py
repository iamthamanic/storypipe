"""Format / time-base checks (E1). Applied to every production; legacy 12/24 fps stays valid."""
from __future__ import annotations

from ..errors import StoryPipeError


def validate_format(fmt: dict) -> None:
    w, h = int(fmt.get("width") or 0), int(fmt.get("height") or 0)
    afps, dfps = int(fmt.get("animation_fps") or 0), int(fmt.get("delivery_fps") or 0)
    sr = int(fmt.get("sample_rate") or 0)
    if w <= 0 or h <= 0:
        raise StoryPipeError("BAD_FORMAT", f"format width/height must be positive, got {w}x{h}", stage="validate")
    if afps <= 0 or dfps <= 0:
        raise StoryPipeError("BAD_FORMAT", f"animation_fps and delivery_fps must be positive, got {afps}/{dfps}", stage="validate")
    if sr <= 0 or sr % afps:
        raise StoryPipeError("BAD_TIMEBASE", f"sample_rate {sr} must be divisible by animation_fps {afps}", stage="validate")
    if dfps % afps:
        raise StoryPipeError("BAD_FPS", f"delivery_fps {dfps} must be an integer multiple of animation_fps {afps}", stage="validate")
    pw = int(fmt.get("preview_width") or 0)
    if pw <= 0:
        raise StoryPipeError("BAD_FORMAT", f"preview_width must be positive, got {pw}", stage="validate")
