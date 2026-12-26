"""Timeline compilation and per-frame state evaluation package."""
from __future__ import annotations

from .body import (
    _clip_parts as _clip_parts, _drift as _drift,
    _first_detach_frame as _first_detach_frame, _freeze_detached as _freeze_detached,
    animation_of as animation_of, key_at as key_at,
    part_flight_at as part_flight_at, setup_start as setup_start,
)
from .captions import (
    caption_words as caption_words, chunk_words as chunk_words,
    compile_timeline as compile_timeline, q as q, resolve_anchor as resolve_anchor, wrap as wrap,
)
from .frame import frame_state as frame_state
from .motion_state import (
    _body_state as _body_state, _secondary as _secondary, gaze_of as gaze_of, view_of as view_of,
)
from .motion_state import GAZE_DIRS as GAZE_DIRS
