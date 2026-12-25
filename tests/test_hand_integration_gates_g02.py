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
    bundle = gc.default_grip_first_bundle()
    if not (bundle / "summary.json").is_file():
        pytest.skip("requires private g02cd_work grip-first bundle")
    r = gc.check_g02()
    assert r.status == "PASS", r.reasons


def test_g02_fails_closed_blocked_when_bundle_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("STORYPIPE_GRIP_BUNDLE", str(tmp_path / "missing_bundle"))
    r = gc.check_g02()
    assert r.status == "BLOCKED"
    assert any("missing" in reason for reason in r.reasons)
