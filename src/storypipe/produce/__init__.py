"""Production orchestrator package (preserves monkeypatch hooks on storypipe.produce)."""
from __future__ import annotations

from ..align import align_line as align_line, aligner_identity as aligner_identity, transcribe as transcribe
from .hydrate import (
    new_run_id as new_run_id,
    production_id as production_id,
    registry_files as registry_files,
    run_fingerprint as run_fingerprint,
)
from .qa import VISIBILITY_VERSION as VISIBILITY_VERSION
from .runner import (
    FRAME_META_COORDS as FRAME_META_COORDS,
    STAGES as STAGES,
    Production as Production,
    invocation_events as invocation_events,
)
from .stages_render import _frame_png as _frame_png
