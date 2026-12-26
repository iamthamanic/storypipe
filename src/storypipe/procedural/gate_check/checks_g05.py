"""G05 portable review-package verification gate."""
from __future__ import annotations

from .core import _private_evidence_root

import hashlib
import json
from pathlib import Path
import zipfile

from .core import GateResult, REPO, _blocked, _fail, _pass, _sha256, git_head
from .g05_media import _is_bare_pass_record, _resolve_package_zip, _select_g05_record, source_mp4_mismatch, validate_review_mp4_bytes


def _gc():
    from storypipe.procedural import gate_check as _m
    return _m


def check_g05() -> GateResult:
    """G05: reproducible portable package pinned strictly to current HEAD + SHA256 verified (issue #9)."""
    # Bare PASS is FAIL, not BLOCKED. BUILT inventory is not that verdict.
    _rec_path, doc, parse_err = _select_g05_record()
    if parse_err:
        return _blocked("g05", parse_err)
    if doc is not None and _is_bare_pass_record(doc):
        return _fail(
            "g05",
            "PASS flag without raw_evidence/command/pytest_nodeids (fail-closed)",
            evidence={"path": str(_rec_path)},
        )

    # Always re-verify against immutable package_inventory.json — do not sticky-fail on a
    # previous write_gate_result that lacked raw_evidence (C2 builder/check separation).

    lock = REPO / "experimental/procedural-hand-three/package-lock.json"
    reasons: list[str] = []
    if not lock.is_file():
        reasons.append("package-lock.json missing (npm ci pin required)")
    elif "storypipe-private" in lock.read_text(encoding="utf-8"):
        reasons.append("package-lock.json references storypipe-private")
    for g in ("g00", "g01", "g02", "g03", "g04"):
        r_g = _gc().run_gate(g)
        if r_g.status != "PASS":
            reasons.append(f"prerequisite {g}={r_g.status}")
    if reasons:
        return _blocked("g05", *reasons)

    if doc is None or _rec_path is None:
        missing_at = _private_evidence_root() / "g05" / "package_inventory.json"
        return _blocked("g05", f"G05 package record missing at {missing_at} — run build_grokbot_review_package.py")

    head = git_head()
    rec_sha = str(doc.get("engine_sha") or "")
    if rec_sha != head:
        return _blocked(
            "g05",
            f"stale G05 record: engine_sha={rec_sha[:12]} != current HEAD={head[:12]}",
            evidence={"record_sha": rec_sha, "head": head},
        )

    raw = doc.get("raw_evidence") or {}
    zip_sha_expect = str(raw.get("zip_sha256") or "")
    manifest_sha_expect = str(raw.get("manifest_sha256") or "")
    if not zip_sha_expect or not manifest_sha_expect:
        return _blocked("g05", "G05 record missing zip_sha256 or manifest_sha256")

    zip_path = _resolve_package_zip(raw)
    if zip_path is None:
        return _blocked(
            "g05",
            f"G05 portable package ZIP missing/unreachable: {raw.get('zip_relpath') or raw.get('zip')}",
        )
    actual_zip_sha = _sha256(zip_path)
    if actual_zip_sha != zip_sha_expect:
        return _blocked(
            "g05",
            f"G05 ZIP sha256 mismatch: got={actual_zip_sha[:12]} != expected={zip_sha_expect[:12]}",
            evidence={"zip": str(zip_path), "actual": actual_zip_sha, "expected": zip_sha_expect},
        )

    # Verify manifest.json, SHA256SUMS.txt, inner g02cd/SHA256SUMS.txt, required artifacts & zero /Users/ paths

    # C2: all nine review roles — six G04 views + three spatial sequences (not only two q34 clips).
    # G04 views 48f@24fps; ten-stage spatial 120f@24fps; behind-body 48f@24fps.
    review_role_contract = {
        "g03_g04/g04_right_front_48f.mp4": (48, 24.0),
        "g03_g04/g04_right_q34_48f.mp4": (48, 24.0),
        "g03_g04/g04_right_side_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_front_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_q34_48f.mp4": (48, 24.0),
        "g03_g04/g04_left_side_48f.mp4": (48, 24.0),
        "spatial_hand_arm/ten_stage_perspective/ten_stage_perspective.mp4": (120, 24.0),
        "spatial_hand_arm/ten_stage_ortho/ten_stage_ortho.mp4": (120, 24.0),
        "spatial_hand_arm/behind_body_occlusion/behind_body_occlusion.mp4": (48, 24.0),
    }
    required_review_mp4s = (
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
    required_members = (
        "manifest.json",
        "SHA256SUMS.txt",
        "g02cd/summary.json",
        "g02cd/SHA256SUMS.txt",
        "g03_g04/g04_hold_contacts.json",
        "g03_g04/g04_left_hold_contacts.json",
        "spatial_hand_arm/spatial_acceptance_report.json",
        *required_review_mp4s,
    )

    def _validate_review_mp4_bytes(rel: str, payload: bytes) -> str | None:
        return validate_review_mp4_bytes(rel, payload, role_specs=review_role_contract)


    def _source_mp4_mismatch(rel: str, payload: bytes) -> str | None:
        return source_mp4_mismatch(rel, payload, stage_pins={}, stage_dir=Path('.'))


    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        missing_req = [m for m in required_members if m not in names]
        if missing_req:
            return _blocked("g05", f"G05 ZIP missing required members: {missing_req}")
        m_bytes = zf.read("manifest.json")
        actual_manifest_sha = hashlib.sha256(m_bytes).hexdigest()
        if actual_manifest_sha != manifest_sha_expect:
            return _blocked("g05", "G05 ZIP manifest.json sha256 mismatch")
        if "/Users/" in m_bytes.decode("utf-8", errors="replace"):
            return _blocked("g05", "G05 ZIP manifest.json contains non-portable /Users/ path")
        m_doc = json.loads(m_bytes.decode("utf-8"))
        if m_doc.get("engine_sha") != head:
            return _blocked("g05", f"G05 ZIP manifest engine_sha {m_doc.get('engine_sha')} != HEAD {head}")

        files_list = m_doc.get("files") or []
        if not isinstance(files_list, list) or not files_list:
            return _blocked("g05", "G05 ZIP manifest missing non-empty files[] inventory")
        for row in files_list:
            rel = str(row.get("path") or "")
            exp_h = str(row.get("sha256") or "")
            if rel not in names or not exp_h:
                return _blocked("g05", f"G05 ZIP missing/incomplete manifest file entry: {rel}")
            if hashlib.sha256(zf.read(rel)).hexdigest() != exp_h:
                return _blocked("g05", f"G05 ZIP member sha256 mismatch: {rel}")

        def _verify_sums_text(sums_member: str, prefix: str = "") -> str | None:
            raw_txt = zf.read(sums_member).decode("utf-8", errors="replace")
            lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
            if not lines:
                return f"{sums_member} is empty"
            for ln in lines:
                parts = ln.split(None, 1)
                if len(parts) != 2:
                    return f"malformed line in {sums_member}: {ln}"
                exp_h, rel = parts[0], parts[1].lstrip("./")
                full = f"{prefix}{rel}"
                if full not in names:
                    return f"{sums_member} lists missing member: {full}"
                if hashlib.sha256(zf.read(full)).hexdigest() != exp_h:
                    return f"{sums_member} sha256 mismatch for {full}"
            return None

        if err := _verify_sums_text("SHA256SUMS.txt", ""):
            return _blocked("g05", f"G05 ZIP {err}")
        if err := _verify_sums_text("g02cd/SHA256SUMS.txt", "g02cd/"):
            return _blocked("g05", f"G05 ZIP {err}")

        for check_json in (
            "spatial_hand_arm/spatial_acceptance_report.json",
            "g03_g04/right_render/manifest.json",
            "g03_g04/left_render/manifest.json",
        ):
            if check_json in names and "/Users/" in zf.read(check_json).decode("utf-8", errors="replace"):
                return _blocked("g05", f"G05 ZIP {check_json} contains non-portable /Users/ path")

        media_errors: list[str] = []
        role_digests: list[str] = []
        for mp4_rel in required_review_mp4s:
            payload = zf.read(mp4_rel)
            role_digests.append(hashlib.sha256(payload).hexdigest())
            media_err = _validate_review_mp4_bytes(mp4_rel, payload)
            if media_err:
                media_errors.append(media_err)
                continue
            src_err = _source_mp4_mismatch(mp4_rel, payload)
            if src_err:
                media_errors.append(src_err)
        if len(set(role_digests)) < len(required_review_mp4s):
            media_errors.append(
                "review MP4s are not content-distinct "
                f"({len(set(role_digests))}/{len(required_review_mp4s)} unique) — "
                "identical or synthetic clips rejected"
            )
        if media_errors:
            return _blocked("g05", "G05 ZIP media validation failed", evidence={"media": media_errors})

    return _pass(
        "g05",
        evidence={
            "engine_sha": head,
            "zip_relpath": raw.get("zip_relpath") or zip_path.name,
            "zip_sha256": actual_zip_sha,
            "manifest_sha256": actual_manifest_sha,
        },
        reasons=["G00-G04 live PASS + portable ZIP + manifest verified for current HEAD"],
    )
