"""PH-G02 skinned mesh contact gates (issue #6).

Requires Node + Playwright/Chrome. Marks BLOCKED if runtime unavailable.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from storypipe.errors import StoryPipeError
from storypipe.procedural import gate_check as gc
from storypipe.procedural.skin_contact import evaluate_contact, run_contact_measure

REPO = Path(__file__).resolve().parents[1]
PKG = REPO / "experimental/procedural-hand-three"


def _runtime_ok() -> bool:
    if not shutil.which("node"):
        return False
    if not (PKG / "node_modules/playwright-core").is_dir():
        return False
    if not (PKG / "node_modules/three").is_dir():
        return False
    return True


pytestmark = pytest.mark.skipif(not _runtime_ok(), reason="Node/playwright-core/three required for G02")


def test_contact_measure_right_green(tmp_path):
    out = tmp_path / "c.json"
    doc = run_contact_measure(side="right", out_path=out)
    assert out.is_file()
    errs = evaluate_contact(doc, expect_ok=True)
    assert errs == [], (errs, doc.get("fingers"))


def test_contact_negative_offset_fails(tmp_path):
    out = tmp_path / "bad.json"
    # 15 mm away from prop along wrist→prop must break ≤2 mm mesh contact.
    doc = run_contact_measure(side="right", out_path=out, mutate_offset_mm=15.0)
    assert doc.get("ok") is False
    errs = evaluate_contact(doc, expect_ok=False)
    assert errs == [], errs


def test_g02_gate_pass():
    r = gc.check_g02()
    assert r.status == "PASS", r.reasons
    path = gc.write_gate_result(r)
    doc = json.loads(path.read_text())
    doc["command"] = "pytest tests/test_hand_integration_gates_g02.py"
    doc["pytest_nodeids"] = ["tests/test_hand_integration_gates_g02.py"]
    doc["raw_evidence"] = r.evidence
    doc["engine_sha"] = gc.git_head()
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
