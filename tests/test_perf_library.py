"""Performance & parity tests for Library.file / build_index / validate caching."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from storypipe.errors import StoryPipeError
from storypipe.library import Library


def _make_shared_svg_library(root: Path) -> Library:
    lib_dir = root / "library"
    lib_dir.mkdir(parents=True, exist_ok=True)
    (lib_dir / "body.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><path id="torso" d="M0 0h10v10H0z"/></svg>')
    (lib_dir / "eye.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="2"/></svg>')
    (lib_dir / "mouth.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><path d="M1 1h8"/></svg>')
    manifest = {
        "schema_version": "1.0",
        "library_id": "perf-test",
        "rigs": {
            "hero": {
                "species": "human",
                "fang_count": 0,
                "status": "draft",
                "angles": {
                    ang: {
                        "base": "body.svg",
                        "eyes": {"neutral": "eye.svg", "happy": "eye.svg", "sad": "eye.svg"},
                        "mouths": {"X": "mouth.svg", "A": "mouth.svg", "B": "mouth.svg"},
                    }
                    for ang in ("front", "three_quarter_left", "profile_left")
                },
            }
        },
    }
    (lib_dir / "manifest.json").write_text(json.dumps(manifest))
    lib = Library(lib_dir)
    lib.write_index()
    return lib


def test_build_index_deduplicates_shared_file_hashing_and_svg_reads(tmp_path: Path):
    lib = _make_shared_svg_library(tmp_path)
    with (
        patch("storypipe.library.sha_file", wraps=__import__("storypipe.util", fromlist=["sha_file"]).sha_file) as mock_sha,
        patch("storypipe.library.read_svg", wraps=__import__("storypipe.svgsafe", fromlist=["read_svg"]).read_svg) as mock_svg,
    ):
        idx = lib.build_index()
    assert len(idx["entries"]) == 21  # 3 views * (1 base + 3 eyes + 3 mouths)
    # 3 unique SVGs + 1 manifest.json hash
    assert mock_sha.call_count == 4
    assert mock_svg.call_count == 3


def test_validate_still_detects_modified_file_and_unsafe_path(tmp_path: Path):
    lib = _make_shared_svg_library(tmp_path)
    assert lib.validate()["status"] == "pass"

    # Mutate shared file on disk after indexing -> validate must still catch hash mismatch
    (lib.root / "eye.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="6" cy="6" r="2"/></svg>')
    res = lib.validate()
    assert res["status"] == "fail"
    assert any("hash mismatch" in e for e in res["errors"])

    # Traversal must still fail closed
    with pytest.raises(StoryPipeError) as exc:
        lib.file("../escape.svg")
    assert exc.value.code == "UNSAFE_PATH"


def test_symlink_escape_inside_cached_parent_dir_raises_unsafe_path(tmp_path: Path):
    outside = tmp_path / "outside.svg"
    outside.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    lib = _make_shared_svg_library(tmp_path)
    sub = lib.root / "parts"
    sub.mkdir()
    good = sub / "ok.svg"
    good.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    # Warm _resolved_dirs cache for "parts"
    assert lib.file("parts/ok.svg") == good.resolve()
    link = sub / "escape.svg"
    link.symlink_to(outside)
    with pytest.raises(StoryPipeError) as exc:
        lib.file("parts/escape.svg")
    assert exc.value.code == "UNSAFE_PATH"


def test_stat_cache_hits_when_unchanged_and_invalidates_on_change(tmp_path: Path):
    class _Proj:
        def __init__(self, cache_dir: Path):
            self._c = cache_dir

        def path(self, name: str) -> Path:
            assert name == "cache"
            return self._c

    lib = _make_shared_svg_library(tmp_path)
    cache_dir = tmp_path / "proj_cache"
    proj = _Proj(cache_dir)

    lib_cold = Library(lib.root, project=proj)
    idx1 = lib_cold.build_index()
    assert (cache_dir / "library_stat_v1.json").is_file()
    # Stat cache must never live inside library/
    assert not (lib.root / "library_stat_v1.json").exists()

    with patch("storypipe.library.inspect_svg_file", side_effect=AssertionError("should hit stat cache")):
        lib_warm = Library(lib.root, project=proj)
        idx2 = lib_warm.build_index()
    assert idx1["entries"] == idx2["entries"]

    # Modify file -> stat cache invalidates -> validate detects hash mismatch fail-closed
    eye = lib.root / "eye.svg"
    eye.write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="7" cy="7" r="3"/></svg>')
    res = Library(lib.root, project=proj).validate()
    assert res["status"] == "fail"
    assert any("hash mismatch" in e for e in res["errors"])


def test_single_pass_inspect_png_parity_and_corrupt_fails_closed(tmp_path: Path):
    from PIL import Image
    from storypipe.raster import inspect_png

    rgba = tmp_path / "ok_rgba.png"
    Image.new("RGBA", (8, 8), (10, 20, 30, 255)).save(rgba)
    info = inspect_png(tmp_path, "ok_rgba.png", True)
    assert info["w"] == 8 and info["h"] == 8 and info["mode"] == "RGBA" and info["has_alpha"] is True
    assert len(info["sha256"]) == 64

    rgb = tmp_path / "ok_rgb.png"
    Image.new("RGB", (8, 8), (10, 20, 30)).save(rgb)
    assert inspect_png(tmp_path, "ok_rgb.png", False)["has_alpha"] is False
    with pytest.raises(StoryPipeError) as exc:
        inspect_png(tmp_path, "ok_rgb.png", True)
    assert exc.value.code == "RASTER_ALPHA"

    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not-a-png")
    with pytest.raises(StoryPipeError) as exc2:
        inspect_png(tmp_path, "bad.png", True)
    assert exc2.value.code == "RASTER_INVALID"
