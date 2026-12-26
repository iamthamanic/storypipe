"""G05 review-package path resolution, bare-PASS detection, and MP4 member validators."""
from __future__ import annotations

from .core import _PRIVATE_EVIDENCE_DEFAULT, _PUBLIC_EVIDENCE_DEFAULT, _private_evidence_root

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from .core import _sha256


def _gc():
    from storypipe.procedural import gate_check as _m
    return _m


def _resolve_package_zip(raw: dict) -> Path | None:
    review_dir = os.environ.get("STORYPIPE_REVIEW_DIR")
    priv = _private_evidence_root()
    cands: list[Path] = []
    if raw.get("zip_relpath"):
        if review_dir:
            cands.append(Path(review_dir) / str(raw["zip_relpath"]))
        cands.append(priv / str(raw["zip_relpath"]))
    if raw.get("zip"):
        p_zip = Path(str(raw["zip"])).expanduser()
        cands.append(p_zip)
        if review_dir:
            cands.append(Path(review_dir) / p_zip.name)
    for c in cands:
        if c.is_file():
            return c
    return None


def _is_bare_pass_record(doc: dict) -> bool:
    """PASS with no raw package pin, command, or pytest ids. BUILT inventory is not this."""
    status = str(doc.get("status") or "").upper()
    if status != "PASS":
        return False
    raw = doc.get("raw_evidence") or {}
    if isinstance(raw, dict) and (raw.get("zip_sha256") or raw.get("manifest_sha256") or raw.get("zip_relpath")):
        return False
    if doc.get("command") or doc.get("pytest_nodeids"):
        return False
    ev = doc.get("evidence") or {}
    if isinstance(ev, dict) and (ev.get("zip_sha256") or ev.get("zip_relpath") or ev.get("manifest_sha256")):
        return False
    return True


def _g05_record_dirs() -> list[Path]:
    """Record directories. A patched evidence root is used alone so a real inventory cannot hide a fixture."""
    isolated = (
        _gc().EVIDENCE_ROOT != _PUBLIC_EVIDENCE_DEFAULT or _gc().PRIVATE_EVIDENCE != _PRIVATE_EVIDENCE_DEFAULT
    )
    if isolated:
        dirs: list[Path] = []
        if _gc().PRIVATE_EVIDENCE != _PRIVATE_EVIDENCE_DEFAULT:
            dirs.append(_gc().PRIVATE_EVIDENCE / "g05")
        if _gc().EVIDENCE_ROOT != _PUBLIC_EVIDENCE_DEFAULT:
            dirs.append(_gc().EVIDENCE_ROOT / "g05")
        return dirs
    return [_private_evidence_root() / "g05", _gc().EVIDENCE_ROOT / "g05"]


def _select_g05_record() -> tuple[Path | None, dict | None, str | None]:
    """Pick the G05 document. Returns ``(path, doc, error)``."""
    rec_env = os.environ.get("STORYPIPE_G05_RECORD")
    if rec_env:
        candidates = [Path(rec_env).expanduser()]
    else:
        candidates = []
        for directory in _g05_record_dirs():
            candidates.append(directory / "package_inventory.json")
            candidates.append(directory / "result.json")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            return path, None, f"corrupt G05 record: {e}"
        return path, doc, None
    return None, None, None



def validate_review_mp4_bytes(rel: str, payload: bytes, *, role_specs: dict) -> str | None:
    """Reject empty/stub/corrupt/underspec members. Decodes via ffprobe (fail-closed).

    Review contract: H.264, >=320px on both axes, ~48 frames (G04 view clips /
    spatial sequences are never 64x64 synthetic blacks).
    """
    if len(payload) < 256:
        return f"{rel}: too small ({len(payload)} bytes) — empty/stub MP4 rejected"
    # Minimal ISO BMFF / ftyp presence (real containers); reject bare ASCII stubs.
    if b"ftyp" not in payload[:64] and b"ftyp" not in payload[:256]:
        return f"{rel}: missing ftyp box — not a decodable MP4 container"
    with tempfile.TemporaryDirectory(prefix="g05_mp4_") as td:
        tmp = Path(td) / "clip.mp4"
        tmp.write_bytes(payload)
        try:
            proc = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    str(tmp),
                ],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except FileNotFoundError:
            return f"{rel}: ffprobe not available — cannot validate media"
        except subprocess.TimeoutExpired:
            return f"{rel}: ffprobe timed out"
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[:240]
            return f"{rel}: ffprobe failed ({proc.returncode}): {err or 'no stderr'}"
        try:
            meta = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            return f"{rel}: ffprobe returned non-JSON"
        streams = meta.get("streams") or []
        vstreams = [s for s in streams if s.get("codec_type") == "video"]
        if not vstreams:
            return f"{rel}: no video stream"
        vs = vstreams[0]
        codec = str(vs.get("codec_name") or "").lower()
        if codec not in {"h264", "avc1"}:
            return f"{rel}: codec {codec or '?'} rejected — review MP4s must be H.264"
        try:
            width = int(vs.get("width") or 0)
            height = int(vs.get("height") or 0)
        except (TypeError, ValueError):
            width = height = 0
        if width < 320 or height < 320:
            return f"{rel}: resolution {width}x{height} too small — unknown/synthetic source"
        fmt = meta.get("format") or {}
        try:
            duration = float(fmt.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        nb_raw = vs.get("nb_frames")
        nb: int | None = None
        if nb_raw is not None:
            try:
                nb = int(nb_raw)
            except (TypeError, ValueError):
                nb = None
        def _stream_fps(stream: dict) -> float:
            rate = str(stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1")
            if "/" in rate:
                num_s, den_s = rate.split("/", 1)
                try:
                    den = float(den_s)
                    return float(num_s) / den if den else 0.0
                except ValueError:
                    return 0.0
            try:
                return float(rate)
            except ValueError:
                return 0.0

        fps = _stream_fps(vs)
        if nb is None and duration > 0 and fps > 0:
            nb = int(round(duration * fps))
        expect = role_specs.get(rel)
        if expect is None:
            return f"{rel}: no review-role frame/fps contract"
        exp_frames, exp_fps = expect
        if nb != exp_frames:
            return f"{rel}: nb_frames={nb} != contract {exp_frames} @ {exp_fps:.0f}fps"
        if abs(fps - exp_fps) > 0.51:
            return f"{rel}: fps={fps:.3f} != contract {exp_fps:.0f}"
    return None


def source_mp4_mismatch(rel: str, payload: bytes, *, stage_pins: dict, stage_dir: Path) -> str | None:
    """Reject ZIP members whose bytes are not pinned in the private review stage.

    Unknown/synthetic content (valid MP4 but never produced by the builder stage)
    must fail closed — matches probe case nine_wrong_content.
    """
    stage = _private_evidence_root() / "grokbot_review_stage" / rel
    if not stage.is_file():
        return f"{rel}: unknown source — missing private stage pin at grokbot_review_stage/{rel}"
    if _sha256(stage) != hashlib.sha256(payload).hexdigest():
        return f"{rel}: source pin mismatch vs grokbot_review_stage/{rel}"
    return None
