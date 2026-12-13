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
    out = tmp_path / "three_poses.json"
    doc = export_clip_json(None, out_path=out, n_frames=36)
    assert doc["schema"] == "storypipe.procedural.hand_three/0.2"
    assert doc["renderer"] == "skinned_glb"
    assert doc["materials"]["bottle_body"] == "#c98e4d"
    assert doc["assets"]["hand_glb"].endswith(".glb")
    assert doc["grip"]["stable"] is True
    assert doc["notes"]["python_grasp_overwrite"] is False
    assert out.is_file()
    assert len(doc["frames"]) == 36
    # Linked frames keep prop via handBone transform invariant marker.
    hold = next(f for f in doc["frames"] if f["phase"] == "hold")
    assert hold["linked"] is True
    assert len(hold["hand_world"]) == 16
    assert len(hold["prop_world"]) == 16
    phases = {f["phase"] for f in doc["frames"]}
    for need in ("approach", "close", "hold", "lift", "rotate", "place", "release"):
        assert need in phases


def test_experimental_three_module_in_repo():
    root = Path(__file__).resolve().parents[1]
    render = root / "experimental/procedural-hand-three/src/render.mjs"
    app = root / "experimental/procedural-hand-three/src/app.js"
    assets = root / "experimental/procedural-hand-three/assets/webxr-right.glb"
    assert render.is_file()
    assert app.is_file()
    assert assets.is_file()
    text = (root / "experimental/procedural-hand-three/README.md").read_text()
    assert "storypipe.procedural.hand_three" in text
    assert "buildPalmSurface" not in app.read_text()
    assert "GLTFLoader" in app.read_text()
    assert "gripLookAt" not in app.read_text()


def test_produce_does_not_import_procedural_runtime():
    """Produce must not call the procedural-hand PoC (integration not activated)."""
    import storypipe.produce as produce

    src = inspect.getsource(produce)
    assert "procedural-hand" not in src
    assert "best_grasp" not in src
    assert "three_export" not in src
