"""Run fingerprinting, input snapshotting, and parent-run stage hydration (extracted from produce.py)."""
from __future__ import annotations

import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..buildinfo import engine_identity
from ..errors import StoryPipeError
from ..library import Library
from ..project import PROJECT_FILE, Project
from ..registry import resolve_role_voice
from ..util import load_json, save_json, sha_file, sha_json

def registry_files(project: Project) -> list[Path]:
    reg = project.opt_path("registry", "registry")
    out = []
    for kind in ("characters", "voices"):
        d = project.snap_dir(reg / kind)
        if d.is_dir():
            out += sorted(d.glob("*.json"))
    return out


def run_fingerprint(project: Project, ep_path: Path, library: Library, lang: str | None = None) -> tuple[str, dict]:
    p = project.data["paths"]
    regf = registry_files(project)
    inputs = {"episode": sha_file(ep_path), "project": sha_file(project.file(PROJECT_FILE)),
              "library_manifest": sha_file(library.manifest_path),
              "library_index": sha_file(library.index_path) if library.index_path.is_file() else None,
              "registry": sha_json({f.parent.name + "/" + f.name: sha_file(f) for f in regf}) if regf else None,
              "substitutions": sha_file(project.file(p["substitutions"])) if p.get("substitutions") else None,
              "language": lang}
    eng = engine_identity()
    return sha_json({"inputs": inputs, "engine": [eng["version"], eng["git_commit"]]})[:16], inputs


def production_id(project: Project, ep_id: str, lang: str, preview: bool) -> str:
    h = sha_json([project.data["name"], ep_id, lang, bool(preview)])[:8]
    return f"{ep_id}.{lang}{'.preview' if preview else ''}.{h}"


def new_run_id() -> str:
    return "R" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)



def snapshot_inputs(prod) -> dict:
    """Copy every structured input into <run>/inputs/files/<project-relative path> (replay/rerender read from here)."""
    root = prod.run_dir / "inputs" / "files"
    files = {}

    def put(src: Path, rel: str):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        files[rel] = {"sha256": sha_file(dst), "bytes": dst.stat().st_size}

    put(prod.project.file(PROJECT_FILE), PROJECT_FILE)
    if "series_preset" in prod.project.data:
        from ..presets import resolved_record
        save_json(prod.run_dir / "inputs" / "resolved_preset.json", resolved_record(prod.project.data))
    snapf = prod.project.snapshot / "files" if prod.project.snapshot else None
    if snapf and prod.ep_path.is_relative_to(snapf):
        ep_rel = str(prod.ep_path.relative_to(snapf))
    elif prod.ep_path.is_relative_to(prod.project.root):
        ep_rel = str(prod.ep_path.relative_to(prod.project.root))
    else:
        ep_rel = f"_external/{prod.ep_path.name}"
    put(prod.ep_path, ep_rel)
    lib_rel = prod.project.data["paths"]["library"]
    put(prod.library.manifest_path, f"{lib_rel}/manifest.json")
    if prod.library.index_path.is_file():
        put(prod.library.index_path, f"{lib_rel}/library_index.json")
    if prod.project.data["paths"].get("substitutions"):
        put(prod.project.file(prod.project.data["paths"]["substitutions"]), prod.project.data["paths"]["substitutions"])
    reg_rel = prod.project.data["paths"].get("registry", "registry")
    for f in registry_files(prod.project):
        put(f, f"{reg_rel}/{f.parent.name}/{f.name}")
    dec = prod.decisions_path()
    if dec.is_file():
        put(dec, str(dec.relative_to(prod.project.root)))
    doc = {"schema_version": "1.0", "kind": "storypipe.run_inputs", "episode": ep_rel, "language": prod.lang,
           "fingerprint": prod.fp, "input_hashes": prod.input_hashes, "files": files,
           "note": "Media (SVG assets, model weights) are referenced by hash via the library index / environment, not copied."}
    save_json(prod.run_dir / "inputs" / "inputs.json", doc)
    return doc


def hydrate_voices_contract(prod, short_voices: dict) -> tuple[dict, dict]:
    """Expand shortened utterances.json voice refs into full registry records for provenance.

    utterances.json stores ``{role: {voice_id, version}}``; ``s_provenance`` needs provider /
    language / approval. Fail closed when a voice_id cannot be loaded from the registry.
    """
    voices, chars = {}, {}
    ep = prod.state.get("episode") or {}
    for role, meta in (short_voices or {}).items():
        if isinstance(meta, dict) and meta.get("provider") and isinstance(meta.get("approval"), dict):
            voices[role] = meta
            continue
        vid = meta.get("voice_id") if isinstance(meta, dict) else meta
        if not vid:
            raise StoryPipeError("SEED_VOICE_INCOMPLETE", f"role {role}: utterances voices entry missing voice_id",
                                 stage="voice")
        try:
            voices[role] = prod.registry.voice(vid)
        except StoryPipeError as e:
            raise StoryPipeError("SEED_VOICE_MISSING", f"role {role}: cannot resolve voice_id {vid} from registry ({e.message})",
                                 stage="voice") from e
        if isinstance(meta, dict) and meta.get("version") is not None and voices[role].get("version") != meta["version"]:
            prod.tr.emit(kind="warning", code="SEED_VOICE_VERSION_DRIFT",
                         message=f"role {role}: registry version {voices[role].get('version')} != seeded {meta['version']}")
        if ep:
            rv = resolve_role_voice(ep, role, prod.registry)
            if rv.get("character"):
                ch = prod.registry.character(rv["character"]["id"])
                chars[role] = {"character_id": ch["character_id"], "version": ch["version"],
                               "approval": ch["approval"]["status"], "rig": ch["rig"], "species": ch["species"],
                               "sha256": sha_json(ch)}
    return voices, chars


def hydrate_stage(prod, stage: str) -> bool:
    """Seed voice/align/compile artifacts from a parent run (model-free render regression).

    Copies saved WAVs + utterances / alignment / timeline into the new run and state so ML
    voice/align are not required. Returns True when hydration succeeded and the stage can be skipped.
    Voice WAV paths must exist and match ``wav_sha256`` when recorded (fail closed).
    """
    parent = prod.seed_parent
    if parent is None or not parent.is_dir():
        return False
    mapping = {
        "voice": ("utterances.json", "utts", "voice"),
        "align": ("alignment.json", "aligns", None),
        "compile": ("timeline.json", "tl", None),
    }
    if stage not in mapping:
        return False
    fname, state_key, voice_dir = mapping[stage]
    src = parent / fname
    if not src.is_file():
        prod.tr.emit(kind="warning", code="SEED_MISSING", message=f"cannot seed {stage}: {src} missing")
        return False
    with prod.tr.span(stage, kind="stage"):
        with prod.tr.step(stage, f"seed_from_parent_{fname}", "storypipe.produce._hydrate_stage") as r:
            data = load_json(src)
            dst = prod.out(fname)
            save_json(dst, data)
            if stage == "voice":
                utts = data.get("utterances") or {}
                for lid, u in utts.items():
                    wp = Path(u.get("wav") or "")
                    if not wp.is_file():
                        cand = parent / "voice" / (wp.name if wp.name else f"{lid}.wav")
                        if cand.is_file():
                            wp = cand
                        else:
                            # also try any wav under parent/voice matching line id prefix
                            alt = parent / "voice"
                            hits = sorted(alt.glob(f"{lid}*.wav")) if alt.is_dir() else []
                            wp = hits[0] if hits else wp
                    if not wp.is_file():
                        raise StoryPipeError("SEED_WAV_MISSING",
                                             f"cannot seed voice: WAV for {lid} missing (looked at {u.get('wav')})",
                                             stage="voice", details=[{"line_id": lid}])
                    got = sha_file(wp)
                    expect = u.get("wav_sha256")
                    if expect and got != expect:
                        raise StoryPipeError("SEED_WAV_HASH_MISMATCH",
                                             f"WAV hash mismatch for {lid}: file {got[:12]}… != recorded {expect[:12]}…",
                                             stage="voice", details=[{"line_id": lid, "path": str(wp)}])
                    dest = prod.out(f"voice/{wp.name}")
                    if not dest.is_file():
                        shutil.copyfile(wp, dest)
                    # re-hash after copy (fail closed if copy truncated)
                    if sha_file(dest) != got:
                        raise StoryPipeError("SEED_WAV_HASH_MISMATCH",
                                             f"copied WAV hash mismatch for {lid}", stage="voice")
                    utts[lid] = {**u, "wav": str(dest), "wav_sha256": got}
                voices, chars = prod._hydrate_voices_contract(data.get("voices") or {})
                # rewrite utterances voices as short refs (stable on-disk contract) but keep full in state
                short = {role: {"voice_id": v["voice_id"], "version": v["version"]} for role, v in voices.items()}
                save_json(dst, {**data, "voices": short or data.get("voices") or {}, "utterances": utts})
                prod.state["utts"] = utts
                prod.state["voices"] = voices
                prod.state["characters"] = chars
            elif stage == "align":
                prod.state["aligns"] = data.get("lines") or data
            elif stage == "compile":
                prod.state["tl"] = data
            r["reason"] = "seeded_from_parent"
            r["status"] = "cached"
            r["result"] = {"parent": str(parent), "file": fname}
            r["outputs"] = [dst]
            prod.skipped_checks.append({"stage": stage, "reason": "seeded_from_parent", "skipped": ["speech_model"]})
            prod.tr.emit(kind="stage_seeded", stage=stage, parent=str(parent), note="model-free path; speech/review ML checks skipped")
    return True
