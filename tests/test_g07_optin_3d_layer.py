"""Tests for G07 opt-in 3D hand+prop raster-layer validation & non-regression."""

from __future__ import annotations

import copy
import inspect
import pytest

from storypipe import produce as _produce
from storypipe.errors import StoryPipeError
from storypipe.render3d import validate_optin_3d_hand_layers


def _base_manifest() -> dict:
    return {
        "props": {
            "medicine_bottle": {"views": {"front": {"path": "props/medicine_bottle.svg"}}},
            "hand3d_medicine_bottle": {
                "views": {
                    "front": {
                        "raster": ["props/hand3d_medicine_bottle/f0000.png"],
                        "hand_3d": {
                            "projection": "orthographic",
                            "replaces_prop": "medicine_bottle",
                            "grip_provenance": {
                                "side": "right",
                                "pose_sha256": "a" * 64,
                                "prop_sha256": "b" * 64,
                                "diameter_mm": 55.0,
                                "contact_ok": True,
                            },
                        },
                    }
                }
            },
        }
    }


def _base_plan(props: list[dict], *, shot_extra: dict | None = None) -> dict:
    shot = {"id": "S1", "events": []}
    if shot_extra:
        shot.update(shot_extra)
    return {
        "episode_id": "EP_TEST",
        "blocks": [
            {
                "id": "B01",
                "props": props,
                "shots": [shot],
            }
        ],
    }


def test_optin_3d_layer_valid_passes() -> None:
    manifest = _base_manifest()
    plan = _base_plan([{"id": "hand3d_medicine_bottle", "view": "front"}])
    res = validate_optin_3d_hand_layers(plan, manifest)
    assert res["checked"] == 1
    assert res["opt_in_assets"][0]["side"] == "right"


def test_optin_3d_layer_rejects_duplicate_2d_prop() -> None:
    manifest = _base_manifest()
    plan = _base_plan(
        [
            {"id": "medicine_bottle", "view": "front"},
            {"id": "hand3d_medicine_bottle", "view": "front"},
        ]
    )
    with pytest.raises(StoryPipeError) as exc:
        validate_optin_3d_hand_layers(plan, manifest)
    assert exc.value.code == "HAND_3D_DUPLICATE_PROP"


def test_optin_3d_layer_rejects_projection_mismatch() -> None:
    manifest = _base_manifest()
    plan = _base_plan(
        [{"id": "hand3d_medicine_bottle", "view": "front"}],
        shot_extra={"projection": "perspective"},
    )
    with pytest.raises(StoryPipeError) as exc:
        validate_optin_3d_hand_layers(plan, manifest)
    assert exc.value.code == "HAND_3D_PROJECTION_MISMATCH"


def test_optin_3d_layer_rejects_missing_or_unvalidated_grip() -> None:
    manifest = _base_manifest()
    bad_manifest = copy.deepcopy(manifest)
    bad_manifest["props"]["hand3d_medicine_bottle"]["views"]["front"]["hand_3d"]["grip_provenance"]["contact_ok"] = False
    plan = _base_plan([{"id": "hand3d_medicine_bottle", "view": "front"}])
    with pytest.raises(StoryPipeError) as exc:
        validate_optin_3d_hand_layers(plan, bad_manifest)
    assert exc.value.code == "HAND_3D_GRIP_UNVALIDATED"

    bad_manifest2 = copy.deepcopy(manifest)
    del bad_manifest2["props"]["hand3d_medicine_bottle"]["views"]["front"]["hand_3d"]["grip_provenance"]
    with pytest.raises(StoryPipeError) as exc2:
        validate_optin_3d_hand_layers(plan, bad_manifest2)
    assert exc2.value.code == "HAND_3D_GRIP_UNVALIDATED"


def test_legacy_plan_without_hand_3d_passes_untouched() -> None:
    manifest = _base_manifest()
    plan = _base_plan([{"id": "medicine_bottle", "view": "front"}])
    snap = copy.deepcopy(plan)
    res = validate_optin_3d_hand_layers(plan, manifest)
    assert res == {"checked": 0, "opt_in_assets": []}
    assert plan == snap


def test_produce_remains_free_of_procedural_hand_imports() -> None:
    src = inspect.getsource(_produce)
    for forbidden in ("procedural-hand", "best_grasp", "three_export"):
        assert forbidden not in src
