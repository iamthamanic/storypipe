"""Tests for StoryPipe 0.9.0 explicit production modes (cartoon | splitscreen)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from storypipe.contract import load_schema
from storypipe.errors import StoryPipeError
from storypipe.modes import list_modes, resolve_mode


def _proj(**data):
    return SimpleNamespace(data=data)


def test_default_mode_is_cartoon():
    res = resolve_mode(_proj(name="s"))
    assert res["mode"] == "cartoon"
    assert res["source"] == "default"


def test_backwards_compat_splitscreen_inference():
    assert resolve_mode(_proj(features={"splitscreen": {"enabled": True}}))["mode"] == "splitscreen"
    assert resolve_mode(_proj(layout={"regions": {"top": {"kind": "cartoon"}}}))["mode"] == "splitscreen"
    assert resolve_mode(_proj(), episode={"source_edit": {"media": "ep", "blocks": []}})["mode"] == "splitscreen"
    assert resolve_mode(_proj(features={"splitscreen": {"enabled": False}}))["mode"] == "cartoon"


def test_explicit_mode_precedence():
    assert resolve_mode(_proj(mode="cartoon"), episode={"mode": "splitscreen"})["mode"] == "splitscreen"
    assert resolve_mode(_proj(mode="splitscreen"), episode={"mode": "cartoon"}, cli_mode="splitscreen")["mode"] == "splitscreen"


def test_invalid_mode_and_conflicts_fail_closed():
    with pytest.raises(StoryPipeError) as e1:
        resolve_mode(_proj(mode="anime3d"))
    assert e1.value.code == "INVALID_MODE"

    with pytest.raises(StoryPipeError) as e2:
        resolve_mode(_proj(mode="cartoon", features={"splitscreen": {"enabled": True}}))
    assert e2.value.code == "MODE_CONFLICT"

    with pytest.raises(StoryPipeError) as e3:
        resolve_mode(_proj(mode="splitscreen", features={"splitscreen": {"enabled": False}}))
    assert e3.value.code == "MODE_CONFLICT"

    with pytest.raises(StoryPipeError) as e4:
        resolve_mode(_proj(mode="splitscreen"), strict_requirements=True)
    assert e4.value.code == "MODE_REQUIREMENT"


def test_schemas_declare_mode_enum():
    for sname in ("project", "episode_plan"):
        sc = load_schema(sname)
        assert sc["properties"]["mode"]["enum"] == ["cartoon", "splitscreen"]


def test_cli_modes_json():
    out = subprocess.check_output(
        [sys.executable, "-m", "storypipe.cli", "modes", "--json"],
        text=True,
        env={"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    payload = json.loads(out)
    assert payload["status"] == "ok"
    assert payload["default"] == "cartoon"
    assert set(payload["modes"]) == {"cartoon", "splitscreen"}
    assert set(list_modes()["modes"]) == {"cartoon", "splitscreen"}


def test_preflight_allows_offscreen_speaker_with_pose_and_expression_events(tmp_path: Path):
    from test_v090_splitscreen import make_split_project
    from storypipe.episode import load_episode
    from storypipe.library import Library
    from storypipe.preflight import preflight
    from storypipe.project import Project

    root = make_split_project(tmp_path / "split_off")
    ep_path = root / "episodes" / "SP01.json"
    ep_data = json.loads(ep_path.read_text(encoding="utf-8"))
    ep_data["blocks"][0]["shots"][0]["events"] = [
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "pose", "target": "h", "value": "neutral"},
        {"at": {"line_id": "L1", "edge": "start"}, "channel": "expression", "target": "h", "value": "neutral"},
    ]
    ep_path.write_text(json.dumps(ep_data), encoding="utf-8")

    proj = Project.load(root)
    lib = Library(proj.path("library"), proj)
    ep, _ = load_episode(ep_path, proj, lib)
    res = preflight(ep, proj, lib, mode="splitscreen")
    assert res["mode"] == "splitscreen"
    assert res["episode_id"] == "SP01"
