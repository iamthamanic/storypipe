"""PH-G03 Katulu style / series bottle calibration (issue #7)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from storypipe.procedural import gate_check as gc

REPO = Path(__file__).resolve().parents[1]
_PHR03_MISSING = bool(gc.verify_private_phr03(gc.load_baseline()))
_BUNDLE_MISSING = not (gc.default_grip_first_bundle() / "summary.json").is_file()
_PRIVATE_G03_MISSING = _PHR03_MISSING or _BUNDLE_MISSING


@pytest.mark.skipif(_PRIVATE_G03_MISSING, reason="requires private PHR-03 reference image and g02cd_work bundle")
def test_g03_gate_pass():
    r = gc.check_g03()
    assert r.status == "PASS", r.reasons


def test_outline_code_present():
    app = (REPO / "experimental/procedural-hand-three/src/app.js").read_text(encoding="utf-8")
    assert "outlineAdded" in app
    assert "SkinnedMesh(o.geometry, mats.outline" in app or "isOutline" in app


def test_g03_calibration_manifest_public():
    from storypipe.procedural.three_export import (
        KATULU_G03_MATERIALS,
        katulu_g03_calibration_manifest,
        validate_katulu_g03_materials,
    )

    man = katulu_g03_calibration_manifest()
    assert man["schema"].startswith("storypipe.katulu_g03")
    assert man["materials"] == KATULU_G03_MATERIALS
    assert validate_katulu_g03_materials(man["materials"]) == []
    assert validate_katulu_g03_materials({"fill": "#ff00ff"}) != []


@pytest.mark.skipif(_PRIVATE_G03_MISSING, reason="requires private PHR-03 reference image and g02cd_work bundle")
def test_negative_wrong_fill_detected(monkeypatch, tmp_path):
    # Mutate export materials via monkeypatch of temporary job check
    from storypipe.procedural import three_export

    real = three_export.export_grip_first_clip_json

    def bad_export(*a, **k):
        doc = real(*a, **k)
        doc["materials"]["fill"] = "#ff00ff"
        path = k.get("out_path") or a[1] if len(a) > 1 else None
        if path:
            Path(path).write_text(json.dumps(doc), encoding="utf-8")
        return doc

    import storypipe.procedural.gate_check as gcm

    monkeypatch.setattr(
        "storypipe.procedural.three_export.export_grip_first_clip_json",
        bad_export,
    )
    r = gcm.check_g03()
    assert r.status == "FAIL"
    assert any("fill" in x for x in r.reasons)


def test_g03_fails_closed_blocked_when_phr03_missing(monkeypatch, tmp_path):
    """Public CI contract: missing private PHR-03 reference must fail closed as BLOCKED."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(
        gc,
        "verify_private_phr03",
        lambda _b: [f"phr03 missing (private): {tmp_path / 'PHR-03.png'}"],
    )
    r = gc.check_g03()
    assert r.status == "BLOCKED"
    assert any("PHR-03" in reason or "phr03" in reason.lower() for reason in r.reasons)
