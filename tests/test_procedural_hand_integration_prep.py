"""Integration-prep guards: experimental Three.js stays off the produce path."""
from __future__ import annotations

import inspect
from pathlib import Path

from storypipe.procedural.scene import SCENE_SCHEMA, scene_manifest
from storypipe.procedural.three_export import export_clip_json


def test_shared_scene_commits_no_private_crs():
    man = scene_manifest()
    assert man["schema"] == SCENE_SCHEMA
    assert "single_world_metres_right_handed" in man["commits"]
    assert "no_private_hand_crs" in man["non_goals_now"]
    assert "produce_compose_wiring" in man["stubs"]


def test_three_export_schema_and_katulu_materials(tmp_path):
    from storypipe.procedural.grasp import best_grasp

    g = best_grasp(yaw_samples=16)
    out = tmp_path / "three_poses.json"
    doc = export_clip_json(g, out_path=out, n_frames=8)
    assert doc["schema"] == "storypipe.procedural.hand_three/0.1"
    assert doc["materials"]["bottle_body"] == "#c98e4d"
    assert out.is_file()
    assert len(doc["frames"]) == 8


def test_experimental_three_module_in_repo():
    root = Path(__file__).resolve().parents[1]
    render = root / "experimental/procedural-hand-three/src/render.mjs"
    app = root / "experimental/procedural-hand-three/src/app.js"
    assert render.is_file()
    assert app.is_file()
    assert "storypipe.procedural.hand_three" in (root / "experimental/procedural-hand-three/README.md").read_text()


def test_produce_does_not_import_procedural_runtime():
    """Produce must not call the procedural-hand PoC (integration not activated)."""
    import storypipe.produce as produce

    src = inspect.getsource(produce)
    assert "procedural-hand" not in src
    assert "best_grasp" not in src
    assert "three_export" not in src
