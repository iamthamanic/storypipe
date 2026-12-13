"""PH-G03 Katulu style / series bottle calibration (issue #7)."""
from __future__ import annotations

import json
from pathlib import Path

from storypipe.procedural import gate_check as gc

REPO = Path(__file__).resolve().parents[1]


def test_g03_gate_pass():
    r = gc.check_g03()
    assert r.status == "PASS", r.reasons
    path = gc.write_gate_result(r)
    doc = json.loads(path.read_text())
    doc["command"] = "pytest tests/test_hand_integration_gates_g03.py"
    doc["pytest_nodeids"] = ["tests/test_hand_integration_gates_g03.py"]
    doc["raw_evidence"] = r.evidence
    doc["engine_sha"] = gc.git_head()
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")


def test_outline_code_present():
    app = (REPO / "experimental/procedural-hand-three/src/app.js").read_text(encoding="utf-8")
    assert "outlineAdded" in app
    assert "SkinnedMesh(o.geometry, mats.outline" in app or "isOutline" in app


def test_negative_wrong_fill_detected(monkeypatch, tmp_path):
    # Mutate export materials via monkeypatch of temporary job check
    from storypipe.procedural import three_export

    real = three_export.export_clip_json

    def bad_export(*a, **k):
        doc = real(*a, **k)
        doc["materials"]["fill"] = "#ff00ff"
        path = k.get("out_path") or a[1] if len(a) > 1 else None
        if path:
            Path(path).write_text(json.dumps(doc), encoding="utf-8")
        return doc

    monkeypatch.setattr(three_export, "export_clip_json", bad_export)
    # check_g03 imports export_clip_json inside — patch module used there
    import storypipe.procedural.gate_check as gcm

    monkeypatch.setattr(
        "storypipe.procedural.three_export.export_clip_json",
        bad_export,
    )
    r = gcm.check_g03()
    assert r.status == "FAIL"
    assert any("fill" in x for x in r.reasons)
