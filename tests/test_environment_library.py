"""Environment library: license gate, scene builder, optional network E2E."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import make_project
from storypipe.environments.license_policy import evaluate_license
from storypipe.environments.scene_builder import build_template
from storypipe.environments.service import EnvironmentService
from storypipe.errors import StoryPipeError


def test_license_cc0_passes():
    rec = evaluate_license("CC0", source="test", extra={"provider": "polyhaven"})
    assert rec.commercial_use and not rec.attribution_required


def test_license_nc_blocked():
    with pytest.raises(StoryPipeError) as exc:
        evaluate_license("CC-BY-NC-4.0", source="test")
    assert exc.value.code == "ENV_LICENSE_BLOCKED"


def test_scene_builder_deterministic():
    ids = ["env_ph_schooldesk_01", "env_ph_greenchair_01", "env_ph_shelf_01", "env_ph_coffeetable_01"]
    a = build_template("office_modern", asset_ids=ids)
    b = build_template("office_modern", asset_ids=ids)
    assert a["id"] == b["id"]
    assert len(a["objects"]) >= 3


@pytest.mark.integration
def test_environment_e2e_bootstrap(project, tmp_path):
    if not shutil.which("node") or not shutil.which("npm"):
        pytest.skip("node/npm required for environment-three renders")
    from storypipe.project import Project

    svc = EnvironmentService(Project.load(project))
    try:
        res = svc.e2e_bootstrap()
    except StoryPipeError as e:
        if e.code in ("ENV_SOURCE_FETCH", "ENV_RENDER_TOOLCHAIN", "ENV_RENDER_FAILED"):
            pytest.skip(f"environment E2E needs network/toolchain: {e.message}")
        raise
    assert res["reference_render_count"] >= 30
    assert len(res["presets"]) == 5
    renders = list(Path(res["reference_render_dir"]).glob("*.png"))
    assert len(renders) >= 30
    for png in renders[:5]:
        assert png.stat().st_size > 5000
    plan = json.loads(Path(res["katulu_plan"]).read_text(encoding="utf-8"))
    assert plan["episode_id"] == "ENVLIB_KATULU_TEST"
    assert plan.get("schema_version", "").startswith("3.")
    assert len(plan["blocks"]) == 3
    assert all(isinstance(b.get("background"), dict) for b in plan["blocks"])
    assert "BLOCKED" in (plan.get("meta") or {}).get("g06_grip", "")