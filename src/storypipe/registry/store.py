"""Character/voice registry store, matching, and schema checks."""
from __future__ import annotations

from ..errors import StoryPipeError
from ..util import check_id, load_json, save_json, utc_now


STATUSES = ("draft", "candidate", "approved", "rejected")


def lang_primary(tag: str | None) -> str:
    return (tag or "").replace("_", "-").split("-")[0].lower()


def lang_match(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    a, b = a.replace("_", "-").lower(), b.replace("_", "-").lower()
    return a == b or lang_primary(a) == lang_primary(b)


def _schema_check(doc, name):
    from ..episode import schema_errors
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
