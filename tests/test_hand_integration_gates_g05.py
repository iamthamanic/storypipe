"""PH-G05 hardened gate checks (issue #9): fail-closed on stale SHA, missing ZIP, or wrong hash."""
from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

from storypipe.procedural import gate_check as gc

REPO = Path(__file__).resolve().parents[1]

_REVIEW_MP4S = (
    "g03_g04/g04_right_front_48f.mp4",
    "g03_g04/g04_right_q34_48f.mp4",
    "g03_g04/g04_right_side_48f.mp4",
    "g03_g04/g04_left_front_48f.mp4",
    "g03_g04/g04_left_q34_48f.mp4",
    "g03_g04/g04_left_side_48f.mp4",
    "spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4",
    "spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4",
    "spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4",
)


def test_package_lock_present_and_clean():
    lock = REPO / "experimental/procedural-hand-three/package-lock.json"
    assert lock.is_file()
    assert "storypipe-private" not in lock.read_text(encoding="utf-8")


def test_no_stale_tracked_g05_result():
    assert not (REPO / ".qa/evidence/hand-integration/g05/result.json").exists()


def test_repro_does_not_target_tracked_pointer():
    poc_dir = REPO / "src/storypipe/procedural/poc"
    poc = "\n".join(p.read_text(encoding="utf-8") for p in sorted(poc_dir.glob("*.py")))
    assert 'reports / "PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md"' not in poc
    assert "VISUAL_REVIEW_POINTER.md" in poc


def _mock_prereqs_pass(monkeypatch):
    monkeypatch.setattr(
        gc,
        "run_gate",
        lambda g, **kw: gc.GateResult(gate=g, status="PASS", reasons=["mock pass"], exit_code=0),
    )


_ROLE_CONTRACT = {
    "g03_g04/g04_right_front_48f.mp4": (48, 24, "red"),
    "g03_g04/g04_right_q34_48f.mp4": (48, 24, "green"),
    "g03_g04/g04_right_side_48f.mp4": (48, 24, "blue"),
    "g03_g04/g04_left_front_48f.mp4": (48, 24, "yellow"),
    "g03_g04/g04_left_q34_48f.mp4": (48, 24, "cyan"),
    "g03_g04/g04_left_side_48f.mp4": (48, 24, "magenta"),
    "spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4": (120, 24, "orange"),
    "spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4": (120, 24, "white"),
    "spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4": (48, 24, "purple"),
}


def _encode_mp4(*, frames: int, fps: int, color: str) -> bytes:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="g05_fx_") as td:
        out = Path(td) / "t.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"color=c={color}:s=640x640:r={fps}",
                "-frames:v", str(frames),
                "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(out),
            ],
            check=True,
            capture_output=True,
        )
        return out.read_bytes()


def _review_valid_mp4_bytes() -> bytes:
    """48f H.264 640x640 black clip (one role shape, not a full nine-role pack)."""
    return _encode_mp4(frames=48, fps=24, color="black")


def _distinct_role_mp4s() -> dict[str, bytes]:
    return {rel: _encode_mp4(frames=n, fps=fps, color=color) for rel, (n, fps, color) in _ROLE_CONTRACT.items()}


def _stage_review_mp4s(home: Path, mp4: bytes | dict[str, bytes]) -> None:
    """Pin bytes under private grokbot_review_stage (builder provenance)."""
    stage = home / "storypipe-private/evidence-hand-integration/grokbot_review_stage"
    items = mp4.items() if isinstance(mp4, dict) else ((rel, mp4) for rel in _REVIEW_MP4S)
    for rel, blob in items:
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)


def _make_portable_zip(
    zpath: Path,
    *,
    head: str,
    corrupt_member: bool = False,
    include_users_path: bool = False,
    stub_mp4: bool = False,
    mp4_bytes: bytes | None = None,
    mp4_by_role: dict[str, bytes] | None = None,
) -> tuple[str, str]:
    mp4 = b"ftypmp42-stub-not-media" if stub_mp4 else (mp4_bytes if mp4_bytes is not None else _review_valid_mp4_bytes())
    inner_files = {
        "g02cd/summary.json": json.dumps({"schema": "g02cd.summary/2", "shared_diameter_mm": 48.5}).encode("utf-8"),
        "g03_g04/g04_hold_contacts.json": b'{"frames_checked": 27}',
        "g03_g04/g04_left_hold_contacts.json": b'{"frames_checked": 27}',
        "spatial_hand_arm/spatial_acceptance_report.json": json.dumps({"runs": {"ten_stage_perspective": {"frames": 120}}}).encode("utf-8"),
    }
    for rel in _REVIEW_MP4S:
        inner_files[rel] = (mp4_by_role or {}).get(rel, mp4)
    g02_sum_line = f"{hashlib.sha256(inner_files['g02cd/summary.json']).hexdigest()}  summary.json\n".encode("utf-8")
    inner_files["g02cd/SHA256SUMS.txt"] = g02_sum_line

    file_entries = []
    sha_lines = []
    for rel, raw in sorted(inner_files.items()):
        h = hashlib.sha256(raw).hexdigest()
        file_entries.append({"path": rel, "sha256": h, "bytes": len(raw)})
        sha_lines.append(f"{h}  {rel}")

    manifest_obj = {
        "engine_sha": head,
        "schema": "storypipe.grokbot_review_package/2.0",
        "files": file_entries,
    }
    if include_users_path:
        manifest_obj["bad_local_path"] = "/Users/dev/private"
    manifest_bytes = json.dumps(manifest_obj, indent=2).encode("utf-8")
    m_sha = hashlib.sha256(manifest_bytes).hexdigest()
    sha_lines.append(f"{m_sha}  manifest.json")
    root_sums = ("\n".join(sorted(sha_lines)) + "\n").encode("utf-8")

    with zipfile.ZipFile(zpath, "w") as zf:
        for rel, raw in sorted(inner_files.items()):
            payload = (b"TAMPERED" if corrupt_member and rel == "g03_g04/g04_hold_contacts.json" else raw)
            zf.writestr(rel, payload)
        zf.writestr("manifest.json", manifest_bytes)
        zf.writestr("SHA256SUMS.txt", root_sums)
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
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    roles = _distinct_role_mp4s()
    _stage_review_mp4s(home, roles)
    zpath = tmp_path / "pkg.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, mp4_by_role=roles)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "BUILT",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "pkg.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "PASS", r.reasons


def test_g05_rejects_unknown_source_without_stage_pin(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # Valid review-shaped MP4s in ZIP, but no grokbot_review_stage pins.
    zpath = tmp_path / "orphan.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "BUILT",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "orphan.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    blob = " ".join(r.reasons) + " " + json.dumps(r.evidence or {})
    assert "unknown source" in blob or "media validation" in blob


def test_g05_fails_closed_on_dummy_manifest_only_zip(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "dummy.zip"
    m_bytes = json.dumps({"engine_sha": head, "schema": "grokbot.review/1.0"}).encode("utf-8")
    m_sha = hashlib.sha256(m_bytes).hexdigest()
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("manifest.json", m_bytes)
    z_sha = hashlib.sha256(zpath.read_bytes()).hexdigest()
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "dummy.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("missing required members" in x for x in r.reasons)


def test_g05_fails_closed_on_corrupted_zip_member(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "corrupt.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, corrupt_member=True)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "corrupt.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("mismatch" in x for x in r.reasons)


def test_g05_fails_closed_on_absolute_user_path_in_manifest(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "abs_path.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, include_users_path=True)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "PASS",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "abs_path.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("/Users/" in x for x in r.reasons)


def test_g05_rejects_stub_or_empty_mp4_members(monkeypatch, tmp_path):
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    zpath = tmp_path / "stub.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, stub_mp4=True)
    rec = tmp_path / "g05_result.json"
    rec.write_text(
        json.dumps({
            "gate": "g05",
            "status": "BUILT",
            "engine_sha": head,
            "raw_evidence": {"zip_relpath": "stub.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    assert any("media validation" in x or "too small" in x or "ftyp" in x for x in r.reasons)


def test_g05_rejects_nine_identical_black_clips(monkeypatch, tmp_path):
    """Stage pins of one black clip copied into every role are not a review package."""
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    black = _encode_mp4(frames=48, fps=24, color="black")
    _stage_review_mp4s(home, black)
    zpath = tmp_path / "blacks.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, mp4_bytes=black)
    rec = tmp_path / "g05_result.json"
    rec.write_text(json.dumps({
        "gate": "g05", "status": "BUILT", "engine_sha": head,
        "raw_evidence": {"zip_relpath": "blacks.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
    }), encoding="utf-8")
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED"
    blob = " ".join(r.reasons) + " " + json.dumps(r.evidence or {})
    assert "content-distinct" in blob or "nb_frames" in blob


def test_g05_rejects_wrong_fps_and_frame_count(monkeypatch, tmp_path):
    """24 frames at 30fps must not satisfy a 48f@24fps G04 role."""
    _mock_prereqs_pass(monkeypatch)
    head = gc.git_head()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    roles = _distinct_role_mp4s()
    bad_rel = "g03_g04/g04_right_front_48f.mp4"
    roles[bad_rel] = _encode_mp4(frames=24, fps=30, color="red")
    _stage_review_mp4s(home, roles)
    zpath = tmp_path / "fps.zip"
    z_sha, m_sha = _make_portable_zip(zpath, head=head, mp4_by_role=roles)
    rec = tmp_path / "g05_result.json"
    rec.write_text(json.dumps({
        "gate": "g05", "status": "BUILT", "engine_sha": head,
        "raw_evidence": {"zip_relpath": "fps.zip", "zip_sha256": z_sha, "manifest_sha256": m_sha},
    }), encoding="utf-8")
    monkeypatch.setenv("STORYPIPE_REVIEW_DIR", str(tmp_path))
    monkeypatch.setenv("STORYPIPE_G05_RECORD", str(rec))
    r = gc.check_g05()
    assert r.status == "BLOCKED", r.reasons
    blob = " ".join(r.reasons) + " " + json.dumps(r.evidence or {})
    assert "nb_frames" in blob or "fps=" in blob

