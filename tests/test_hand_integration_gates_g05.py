"""PH-G05 hardened gate checks (issue #9): fail-closed on stale SHA, missing ZIP, or wrong hash."""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from storypipe.procedural import gate_check as gc

REPO = Path(__file__).resolve().parents[1]


def test_package_lock_present_and_clean():
    lock = REPO / "experimental/procedural-hand-three/package-lock.json"
    assert lock.is_file()
    assert "storypipe-private" not in lock.read_text(encoding="utf-8")


def test_no_stale_tracked_g05_result():
    assert not (REPO / ".qa/evidence/hand-integration/g05/result.json").exists()


def test_repro_does_not_target_tracked_pointer():
    poc = (REPO / "src/storypipe/procedural/poc.py").read_text(encoding="utf-8")
    assert 'reports / "PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md"' not in poc
    assert "VISUAL_REVIEW_POINTER.md" in poc


def _mock_prereqs_pass(monkeypatch):
    monkeypatch.setattr(
        gc,
        "run_gate",
        lambda g, **kw: gc.GateResult(gate=g, status="PASS", reasons=["mock pass"], exit_code=0),
    )


def _make_portable_zip(zpath: Path, *, head: str) -> tuple[str, str]:
    manifest_bytes = json.dumps({"engine_sha": head, "schema": "grokbot.review/1.0"}, indent=2).encode("utf-8")
    m_sha = hashlib.sha256(manifest_bytes).hexdigest()
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("manifest.json", manifest_bytes)
    z_sha = hashlib.sha256(zpath.read_bytes()).hexdigest()
    return z_sha, m_sha


def test_g05_fails_closed_blocked_on_stale_sha(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "pkg.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": "0" * 40,
            "raw_evidence": {"zip_relpath": "pkg.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("stale" in x for x in r.reasons)


def test_g05_fails_closed_blocked_on_missing_package(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "nonexistent.zip", "zip_sha256": "a" * 64, "manifest_sha256": "b" * 64},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("missing" in x for x in r.reasons)


def test_g05_fails_closed_blocked_on_wrong_hash(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "pkg.zip"
    _, m_sha = _make_portable_zip(zpath, head=head)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "pkg.zip", "zip_sha256": "f" * 64, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("mismatch" in x for x in r.reasons)


def test_g05_passes_only_with_matching_head_and_hash_verified_zip(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "pkg.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "pkg.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "PASS", r.reasons
