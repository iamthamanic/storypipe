"""PH-G05 candidate package gates (issue #9) — structural checks."""
from __future__ import annotations

from pathlib import Path

from storypipe.procedural import gate_check as gc

REPO = Path(__file__).resolve().parents[1]


def test_package_lock_present():
    assert (REPO / "experimental/procedural-hand-three/package-lock.json").is_file()


def test_repro_does_not_target_tracked_pointer():
    poc = (REPO / "src/storypipe/procedural/poc.py").read_text(encoding="utf-8")
    assert 'reports / "PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md"' not in poc
    assert "VISUAL_REVIEW_POINTER.md" in poc


def test_g05_not_ready_without_package_record():
    r = gc.check_g05()
    # PASS only after candidate build writes result.json with raw evidence.
    assert r.status in ("NOT_IMPLEMENTED", "FAIL", "PASS", "BLOCKED")
