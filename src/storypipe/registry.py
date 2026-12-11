"""Character + voice registries. The DATA lives in the series project (registry/characters/<id>.json,
registry/voices/<voice_id>.json); the engine ships the schemas (character.v1, voice.v1) and the rules.

Rules:
- every change bumps 'version'; the previous version is kept in <kind>/<id>/history/v<N>.json (never overwritten)
- approval is explicit (storypipe voice approve / character register --approve --by) and recorded (by, at, version)
- an APPROVED voice bound to a character is never swapped automatically: changing it needs --allow-voice-change
  plus a reason, and resets the character to 'candidate'
- new characters/voices are pure data: no engine code change is needed to register them
"""
from __future__ import annotations

import json
from pathlib import Path

from .errors import StoryPipeError
from .util import check_id, load_json, save_json, utc_now

STATUSES = ("draft", "candidate", "approved", "rejected")


def lang_primary(tag: str | None) -> str:
    return (tag or "").replace("_", "-").split("-")[0].lower()


def lang_match(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    a, b = a.replace("_", "-").lower(), b.replace("_", "-").lower()
    return a == b or lang_primary(a) == lang_primary(b)


def _schema_check(doc, name):
    from .episode import schema_errors
    errs = schema_errors(doc, name)
    if errs:
        raise StoryPipeError("REGISTRY_INVALID", f"{name} entry invalid", details=errs)


class Registry:
    def __init__(self, project):
        self.project = project
        self.root = project.opt_path("registry", "registry")

    # ---------------------------------------------------------------- generic
    def _dir(self, kind):
        return self.root / kind

    def _path(self, kind, eid):
        check_id(eid, f"{kind} id")
        return self._dir(kind) / f"{eid}.json"

    def _read_path(self, kind, eid):
        p = self._path(kind, eid)
        rel = p.relative_to(self.project.root)
        return self.project.file(str(rel))

    def exists(self, kind, eid) -> bool:
        return self._read_path(kind, eid).is_file()

    def load(self, kind, eid) -> dict:
        p = self._read_path(kind, eid)
        if not p.is_file():
            raise StoryPipeError("UNKNOWN_" + kind[:-1].upper(), f"no {kind[:-1]} '{eid}' in registry ({self._dir(kind)})")
        d = load_json(p)
        _schema_check(d, kind[:-1])
        return d

    def list(self, kind) -> list[dict]:
        d = self.project.snap_dir(self._dir(kind))
        if not d.is_dir():
            return []
        return [self.load(kind, p.stem) for p in sorted(d.glob("*.json"))]

    def save(self, kind, doc: dict, change: str) -> dict:
        """Write a new version (bumps version, archives the previous one)."""
        idk = "character_id" if kind == "characters" else "voice_id"
        eid = doc[idk]
        p = self._path(kind, eid)
        prev = load_json(p) if p.is_file() else None
        doc = dict(doc)
        doc["version"] = (prev["version"] + 1) if prev else 1
        doc["updated_utc"] = utc_now()
        doc["created_utc"] = doc.get("created_utc") or (prev or {}).get("created_utc") or doc["updated_utc"]
        hist = list((prev or {}).get("changes", []))[-49:]
        hist.append({"version": doc["version"], "utc": doc["updated_utc"], "change": change})
        doc["changes"] = hist
        _schema_check(doc, kind[:-1])
        if prev:
            hp = self._dir(kind) / eid / "history" / f"v{prev['version']}.json"
            if not hp.exists():
                save_json(hp, prev)
        save_json(p, doc)
        return doc

    # ---------------------------------------------------------------- voices
    def voice(self, vid) -> dict:
        return self.load("voices", vid)

    def voices(self) -> list[dict]:
        return self.list("voices")

    def approve_voice(self, vid, by: str, note: str = "") -> dict:
        if not by:
            raise StoryPipeError("APPROVAL_NEEDS_BY", "approval must name who approved (--by)")
        v = self.voice(vid)
        v["approval"] = {"status": "approved", "by": by, "at": utc_now(), "note": note, "approved_version": v["version"] + 1}
        return self.save("voices", v, f"approved by {by}")

    # ---------------------------------------------------------------- characters
    def character(self, cid) -> dict:
        return self.load("characters", cid)

    def characters(self) -> list[dict]:
        return self.list("characters")

    def voice_for(self, character: dict, lang: str) -> str | None:
        vs = character.get("voices", {})
        for k, v in vs.items():
            if k.lower() == (lang or "").lower():
                return v
        for k, v in vs.items():
            if lang_primary(k) == lang_primary(lang):
                return v
        return None

    def define_character(self, doc: dict, allow_voice_change=False, reason: str = "") -> dict:
        cid = check_id(doc["character_id"], "character id")
        prev = self.character(cid) if self.exists("characters", cid) else None
        change = "defined" if prev is None else "redefined"
        new = dict(prev or {}, **{k: v for k, v in doc.items() if v is not None})
        if prev:
            for lang, old in prev.get("voices", {}).items():
                nv = new.get("voices", {}).get(lang)
                if nv == old:
                    continue
                old_ok = self.exists("voices", old) and self.voice(old)["approval"]["status"] == "approved"
                if old_ok or prev.get("approval", {}).get("status") == "approved":
                    if not allow_voice_change or not reason:
                        raise StoryPipeError("VOICE_SWAP_BLOCKED",
                                             f"{cid}: voice for {lang} is bound to approved '{old}'; an approved character voice is never "
                                             "swapped automatically (needs --allow-voice-change --reason)")
                    change += f"; voice {lang}: {old} -> {nv} ({reason})"
            if new != prev and prev.get("approval", {}).get("status") == "approved":
                new["approval"] = {"status": "candidate", "note": "changed after approval; needs re-approval",
                                   "previous": prev.get("approval")}
        new.setdefault("approval", {"status": "candidate"})
        new.setdefault("kind", "storypipe.character")
        new.setdefault("schema_version", "1.0")
        return self.save("characters", new, change)

    def approve_character(self, cid, by: str, note: str = "") -> dict:
        if not by:
            raise StoryPipeError("APPROVAL_NEEDS_BY", "approval must name who approved (--by)")
        c = self.character(cid)
        c["approval"] = {"status": "approved", "by": by, "at": utc_now(), "note": note, "approved_version": c["version"] + 1}
        return self.save("characters", c, f"approved by {by}")


# ---------------------------------------------------------------------- onboarding helpers
def character_gaps(character: dict, project, library) -> dict:
    req = project.data["character_requirements"]
    rig_id = character["rig"]
    try:
        rig = library.rig(rig_id)
    except StoryPipeError:
        return {"character_id": character["character_id"], "rig": rig_id, "missing": [{"asset_id": f"rig/{rig_id}", "kind": "rig"}],
                "complete": False}
    views = character.get("views") or req["views"]
    exprs = sorted(set(req["expressions"]) | set(character.get("expressions") or []))
    missing, present = [], 0
    for v in views:
        pre = f"character/{rig_id}/{v}"
        want = [(f"{pre}/base", "body")]
        if v != "back":
            want += [(f"{pre}/eyes/{e}", "expression") for e in exprs]
            want += [(f"{pre}/mouth/{m}", "mouth") for m in req["visemes"]]
        for aid, kind in want:
            if library.has(aid):
                present += 1
            else:
                missing.append({"asset_id": aid, "kind": kind, "rig": rig_id, "view": v})
    for p in character.get("poses") or []:
        if p not in rig.get("poses", ["neutral"]):
            missing.append({"asset_id": f"pose/{rig_id}/{p}", "kind": "pose", "rig": rig_id, "note": "pose rigs not supported by renderer 0.2"})
    for c in character.get("costumes") or []:
        if c not in rig.get("costumes", ["role_default"]):
            missing.append({"asset_id": f"costume/{rig_id}/{c}", "kind": "costume", "rig": rig_id, "note": "costume overlays not supported by renderer 0.2"})
    return {"character_id": character["character_id"], "rig": rig_id, "species": rig.get("species"), "views": views,
            "expressions": exprs, "present": present, "missing": missing, "complete": not missing}


def workorder(character: dict, gaps: dict, project, library) -> dict:
    rig_id = character["rig"]
    items = []
    for g in gaps["missing"]:
        if g["kind"] in ("pose", "costume", "rig"):
            items.append({**g, "action": "not producible as a library SVG in 0.2 (renderer limitation) - use an explicit substitution"})
            continue
        view, part = g["view"], g["asset_id"].split("/", 3)[3]
        sub, _, name = part.partition("/")
        refs = [a for a in (f"character/{rig_id}/{view}/eyes/neutral", f"character/{rig_id}/{view}/base",
                            f"character/{rig_id}/front/{part}") if library.has(a) and a != g["asset_id"]]
        manifest_key = {"base": ["rigs", rig_id, "angles", view, "base"], "eyes": ["rigs", rig_id, "angles", view, "eyes", name],
                        "mouth": ["rigs", rig_id, "angles", view, "mouths", name]}[sub if sub in ("eyes", "mouth") else "base"]
        target = f"series/characters/{rig_id}/{view}/{(sub + '_' + name) if name else 'base'}.svg"
        items.append({**g, "target_path": target, "manifest_patch": {"at": manifest_key, "value": target},
                      "reference_assets": refs,
                      "constraints": {"viewBox": library.rig(rig_id).get("canvas", [0, 0, 300, 460]), "format": "plain SVG, no raster/script/external refs",
                                      "layer": {"base": 10, "eyes": 20, "mouth": 30}.get(sub, 10),
                                      "must_align_with": f"character/{rig_id}/{view}/base",
                                      "fangs": f"species rule: {project.data['canon'].get('species_fangs', {}).get(gaps.get('species'), 'none')}"},
                      "commands": [f"storypipe assets stage <file.svg> --kind {g['kind']} --target {target} --entry "
                                   + "'" + json.dumps({"at": manifest_key, "value": target}) + "' --json",
                                   "storypipe assets import <staged-dir> --json", f"storypipe character check {character['character_id']} --json"]})
    return {"schema_version": "1.0", "kind": "storypipe.character_workorder", "character_id": character["character_id"],
            "character_version": character.get("version"), "rig": rig_id, "created_utc": utc_now(), "items": items,
            "complete": not items}


def character_check(character: dict, reg: Registry, project, library) -> dict:
    errs, warns = [], []
    gaps = character_gaps(character, project, library)
    if character["rig"] not in library.manifest.get("rigs", {}):
        errs.append(f"unknown rig {character['rig']}")
    else:
        sp = library.rig(character["rig"]).get("species")
        if sp != character.get("species"):
            errs.append(f"species {character.get('species')} contradicts rig species {sp}")
    for m in gaps["missing"]:
        (warns if m["kind"] in ("pose", "costume") or m["asset_id"].endswith("/eyes/blink") else errs).append(f"missing {m['asset_id']}")
    for lang, vid in (character.get("voices") or {}).items():
        if not reg.exists("voices", vid):
            errs.append(f"voice {lang}: '{vid}' not in voice registry")
            continue
        v = reg.voice(vid)
        if not lang_match(v["language"], lang):
            errs.append(f"voice {lang}: '{vid}' is {v['language']}")
        if v["approval"]["status"] != "approved":
            warns.append(f"voice {lang}: '{vid}' is {v['approval']['status']} (not approved)")
    if not character.get("voices"):
        errs.append("no voice bound")
    s = character.get("samples") or {}
    if not s.get("turnaround"):
        warns.append("no sample sheets yet (storypipe character samples)")
    else:
        for k in ("turnaround", "expressions", "mouths"):
            if s.get(k) and not (project.root / s[k]).is_file():
                errs.append(f"sample {k} missing on disk: {s[k]}")
    return {"character_id": character["character_id"], "version": character.get("version"), "status": "pass" if not errs else "fail",
            "errors": errs, "warnings": warns, "gaps": len(gaps["missing"])}


def character_samples(character: dict, reg: Registry, project, library, local_only=True, allow_remote=False, tracer=None) -> dict:
    """Turnaround, expression and mouth sheets from the library + one voice sample per bound language."""
    cid, rig_id = character["character_id"], character["rig"]
    out = project.opt_path("registry", "registry") / "characters" / cid / "samples" / f"v{character['version']}"
    if out.exists() and any(out.iterdir()):
        raise StoryPipeError("SAMPLES_EXIST", f"{out} exists; samples are immutable per character version (define a new version first)")
    out.mkdir(parents=True, exist_ok=True)
    views = [v for v in (character.get("views") or project.data["character_requirements"]["views"])]
    turn = [f"character/{rig_id}/{v}/eyes/neutral" if v != "back" and library.has(f"character/{rig_id}/{v}/eyes/neutral")
            else f"character/{rig_id}/{v}/base" for v in views]
    turn = [a for a in turn if library.has(a)]
    exprs = sorted(k.split("/")[-1] for k in library.index if k.startswith(f"character/{rig_id}/front/eyes/"))
    mouths = [f"character/{rig_id}/front/mouth/{m}" for m in project.data["character_requirements"]["visemes"]
              if library.has(f"character/{rig_id}/front/mouth/{m}")]
    sheets = {
        "turnaround": library.contact_sheet(turn, out / "turnaround.png", cols=len(turn) or 1, cell=220,
                                            title=f"{cid} v{character['version']} turnaround ({rig_id})"),
        "expressions": library.contact_sheet([f"character/{rig_id}/front/eyes/{e}" for e in exprs], out / "expressions.png", cols=6, cell=200,
                                             title=f"{cid} v{character['version']} expressions"),
        "mouths": library.contact_sheet(mouths, out / "mouths.png", cols=9, cell=160, title=f"{cid} v{character['version']} visemes X A-H"),
    }
    rel = {k: str(Path(v).relative_to(project.root)) for k, v in sheets.items()}
    voices = {}
    from .voice import VoiceEngine
    ve = VoiceEngine(project, local_only=local_only, allow_remote=allow_remote, registry=reg)
    for lang, vid in (character.get("voices") or {}).items():
        v = reg.voice(vid)
        text = (v.get("sample_texts") or {}).get(lang) or (v.get("sample_texts") or {}).get(lang_primary(lang)) or \
            _DEFAULT_SAMPLE.get(lang_primary(lang), _DEFAULT_SAMPLE["en"])
        wav = out / f"voice_{lang}.wav"
        rec = ve.render_sample(v, text, wav, lang=lang)
        voices[lang] = {"voice_id": vid, "voice_version": v["version"], "text": text, "wav": str(wav.relative_to(project.root)),
                        "wav_sha256": rec["wav_sha256"], "duration_ms": rec["duration_ms"], "provider": v["provider"]}
    import shutil as _sh
    for k in ("_tiles",):
        if (out / k).is_dir():
            _sh.rmtree(out / k)
    return {"sheets": rel, "voices": voices, "dir": str(out.relative_to(project.root))}


_DEFAULT_SAMPLE = {"en": "Hello. This is my voice sample. One, two, three. Does this sound right?",
                   "es": "Hola. Esta es mi muestra de voz. Uno, dos, tres. ¿Suena bien así?",
                   "fr": "Bonjour. Ceci est mon échantillon de voix. Un, deux, trois. Est-ce que ça sonne bien?",
                   "it": "Ciao. Questo è il mio campione di voce. Uno, due, tre.",
                   "pt": "Olá. Esta é a minha amostra de voz. Um, dois, três.",
                   "de": "Hallo. Das ist meine Stimmprobe. Eins, zwei, drei."}


def migrate_voices_v1(project, reg: Registry, mapping: dict | None = None) -> dict:
    """voices.json (v1) -> registry/voices/*.json + project voice_providers. Returns what was written."""
    rel = project.data["paths"].get("voices")
    if not rel:
        raise StoryPipeError("NOTHING_TO_MIGRATE", "project has no paths.voices")
    src = project.file(rel)
    old = load_json(src)
    written = []
    for role, prof in old.get("profiles", {}).items():
        vid = (mapping or {}).get(role) or f"{role.lower()}.{(prof.get('lang') or 'und').lower()}"
        doc = {"schema_version": "1.0", "kind": "storypipe.voice", "voice_id": vid, "display_name": f"{role} ({prof.get('voice')})",
               "provider": prof["provider"], "provider_voice": prof.get("voice"), "language": prof.get("lang", "en-us"),
               "accent": prof.get("accent"), "model": None, "model_version": None,
               "acting_profile": {"description": prof.get("description", ""), "speed": prof.get("speed", 1.0),
                                  "performance_speed": prof.get("performance_speed", {})},
               "capabilities": {"performances": sorted(prof.get("performance_speed", {}).keys() | {"neutral"}),
                                "speed_control": prof["provider"] == "kokoro", "emotion_control": False},
               "license": prof.get("license") or ("Kokoro-82M Apache-2.0" if prof["provider"] == "kokoro" else "unspecified"),
               "approval": {"status": "candidate", "note": str(prof.get("approval", "candidate, not approved"))},
               "provider_config": {k: v for k, v in prof.items() if k == "takes"}, "migrated_from": f"{rel}#profiles/{role}"}
        if reg.exists("voices", vid):
            continue
        written.append(reg.save("voices", doc, f"migrated from {rel}")["voice_id"])
    return {"voices": written, "providers": old.get("providers", {}), "source": str(src)}


def resolve_role_voice(ep: dict, role: str, reg: Registry) -> dict:
    """Which registry voice speaks 'role' in this (possibly localized) plan. Never substitutes silently."""
    lang = ep.get("language") or "en"
    c = ep["cast"][role]
    loc = ep.get("localized_from")
    res = {"role": role, "language": lang, "voice_id": None, "source": None, "errors": [], "warnings": []}
    ch = None
    if c.get("character"):
        if reg.exists("characters", c["character"]):
            ch = reg.character(c["character"])
            res["character"] = {"id": ch["character_id"], "version": ch["version"], "approval": ch["approval"]["status"]}
        else:
            res["errors"].append(f"character '{c['character']}' not registered")
    if loc:
        vid = (loc.get("voices") or {}).get(role)
        if vid:
            res.update(voice_id=vid, source="localization.voices")
        elif ch and reg.voice_for(ch, lang):
            res.update(voice_id=reg.voice_for(ch, lang), source=f"character {ch['character_id']}.voices[{lang}]")
        else:
            res["errors"].append(f"VOICE_MISSING_LANGUAGE: no voice for role {role} in '{lang}' (bind one in the character registry "
                                 "or localizations.<lang>.voices)")
    else:
        vid = c["voice_profile"]
        res.update(voice_id=vid, source="cast.voice_profile")
        if ch:
            bound = reg.voice_for(ch, lang)
            if bound and bound != vid:
                locked = ch["approval"]["status"] == "approved" or (reg.exists("voices", bound) and reg.voice(bound)["approval"]["status"] == "approved")
                msg = f"cast voice '{vid}' differs from character {ch['character_id']} voice for {lang} '{bound}'"
                if locked:
                    res["errors"].append(f"VOICE_SWAP_BLOCKED: {msg}; approved voices are never swapped automatically")
                else:
                    res["warnings"].append(msg)
    if res["voice_id"] and not reg.exists("voices", res["voice_id"]):
        res["errors"].append(f"voice '{res['voice_id']}' not in voice registry")
    return res
