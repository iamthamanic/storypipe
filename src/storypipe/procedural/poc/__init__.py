"""Experimental procedural hand PoC orchestration package."""
from __future__ import annotations

from .compare import _acceptance_md as _acceptance_md, _build_triple_sheets as _build_triple_sheets, _run_three_renderer as _run_three_renderer, assemble_visual_compare_threejs as assemble_visual_compare_threejs, require_experimental as require_experimental
from .media import _cairosvg_png as _cairosvg_png, _contact_sheet as _contact_sheet, _engine_tip_sha as _engine_tip_sha, _extract_s2_frames as _extract_s2_frames, _ffmpeg_mp4 as _ffmpeg_mp4, _phase_index as _phase_index, _s2_grip_crop as _s2_grip_crop, _sha256 as _sha256, _side_by_side as _side_by_side, _three_renderer_path as _three_renderer_path
from .review import _write_review_md as _write_review_md, assemble_visual_review as assemble_visual_review
from .runner import _assemble_skinned_review_package as _assemble_skinned_review_package, run_poc as run_poc
from .media import VIEWS as VIEWS
from .media import PRIMARY_VIEW as PRIMARY_VIEW
from .media import THREE_RENDERER as THREE_RENDERER
