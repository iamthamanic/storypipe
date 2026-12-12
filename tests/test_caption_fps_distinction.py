"""caption_bbox / FPS: animation_fps must not silently become delivery_fps."""
from __future__ import annotations

from pathlib import Path

from storypipe.animqa import _fps_from_sources


def test_animation_and_delivery_fps_are_distinct_fields(tmp_path: Path):
    frames = tmp_path / "frames.json"
    frames.write_text('{"animation_fps": 24, "delivery_fps": 30, "frames": []}', encoding="utf-8")
    (tmp_path / "environment.json").write_text("{}", encoding="utf-8")
    info = _fps_from_sources(tmp_path, {}, frames_doc={"animation_fps": 24, "delivery_fps": 30})
    assert info["animation_fps"] == 24.0
    assert info["delivery_fps"] == 30.0
    assert info["animation_fps"] != info["delivery_fps"]


def test_missing_delivery_fps_not_copied_from_animation(tmp_path: Path):
    (tmp_path / "environment.json").write_text(
        '{"project": {"format": {"animation_fps": 24}}}', encoding="utf-8"
    )
    info = _fps_from_sources(tmp_path, {}, frames_doc={"animation_fps": 24})
    assert info["animation_fps"] == 24.0
    assert info["delivery_fps"] is None
    assert info["delivery_fps_source"] is None
