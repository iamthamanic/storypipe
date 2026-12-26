"""storypipe CLI package (every command supports --json)."""
from __future__ import annotations

from .handlers_core import (
    cmd_animqa as cmd_animqa, cmd_assets as cmd_assets, 
    cmd_compare_video as cmd_compare_video, cmd_contract as cmd_contract, 
    cmd_doctor as cmd_doctor, cmd_import as cmd_import, 
    cmd_log as cmd_log, cmd_modes as cmd_modes, cmd_preflight as cmd_preflight,
    cmd_review as cmd_review,
    cmd_stage as cmd_stage, cmd_validate as cmd_validate, cmd_version as cmd_version,
)
from .handlers_registry import (
    cmd_character as cmd_character, cmd_hand_gates as cmd_hand_gates,
    cmd_procedural_hand as cmd_procedural_hand, cmd_registry as cmd_registry, cmd_voice as cmd_voice,
)
from .common import (
    EXIT as EXIT, _kv as _kv, _library as _library, _production as _production,
    _project as _project, _resolve_run as _resolve_run, _try_project as _try_project, emit as emit,
)
from .parser import _handle_clip as _handle_clip, build_parser as build_parser, main as main
from .handlers_runs import (
    cmd_compare as cmd_compare, cmd_diagnose as cmd_diagnose,
    cmd_inspect as cmd_inspect, cmd_replay as cmd_replay,
    cmd_rerender as cmd_rerender, cmd_trace as cmd_trace,
)
