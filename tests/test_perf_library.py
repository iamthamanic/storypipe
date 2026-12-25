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
