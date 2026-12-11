"""Localization layer (contract 3.1): one plan + per-language overrides -> a derived, fully valid plan for one language.

Only words change: blocking, cameras, shots and events are shared. Word-anchored events are remapped via the
line's anchor_map (source word_index -> localized word_index); an unmapped word anchor is an error (never guessed).
Explicit captions are taken from the localization or dropped (auto chunker). Audio, alignment, lip-sync, captions and
timeline are then recomputed for that language by the normal pipeline.
"""
from __future__ import annotations

import copy

from .errors import StoryPipeError
from .registry import lang_match, lang_primary
from .util import sha_json


def base_language(ep: dict) -> str:
    return ep.get("language") or "en"


def find_localization(ep: dict, lang: str):
    locs = ep.get("localizations") or {}
    if lang in locs:
        return lang, locs[lang]
    for k, v in locs.items():
        if k.lower() == lang.lower():
            return k, v
    for k, v in locs.items():
        if lang_primary(k) == lang_primary(lang):
            return k, v
    return None, None


def is_base(ep: dict, lang: str | None) -> bool:
    return not lang or lang_match(lang, base_language(ep)) and find_localization(ep, lang)[0] is None


def localize(ep: dict, lang: str | None) -> dict:
    """Return the plan for 'lang' (the plan itself for the base language)."""
    if is_base(ep, lang):
        return ep
    key, loc = find_localization(ep, lang)
    if loc is None:
        raise StoryPipeError("LOCALIZATION_MISSING", f"plan has no localization for '{lang}' (have: {sorted(ep.get('localizations') or {})})")
    from .align import tokens
    errs = []
    out = copy.deepcopy({k: v for k, v in ep.items() if k != "localizations"})
    out["language"] = key
    out["localized_from"] = {"language": key, "base_language": base_language(ep), "plan_sha256": sha_json(ep),
                             "voices": loc.get("voices", {}), "status": loc.get("status")}
    if loc.get("title"):
        out["title"] = loc["title"]
    for b in out["blocks"]:
        for line in b["lines"]:
            ll = loc["lines"].get(line["id"])
            if ll is None:
                errs.append(f"{key}: line {line['id']} not localized")
                continue
            line["text"] = ll["text"]
            line.pop("tts_text", None)
            if ll.get("tts_text"):
                line["tts_text"] = ll["tts_text"]
        lines = {l["id"]: l for l in b["lines"]}
        for s in b["shots"]:
            ll = loc["lines"].get(s["line_id"])
            if ll is None:
                continue
            if ll.get("captions"):
                s["captions"] = copy.deepcopy(ll["captions"])
            else:
                s.pop("captions", None)
            amap = ll.get("anchor_map") or {}
            n = len(tokens(lines[s["line_id"]]["text"]))
            for ev in s.get("events", []):
                for k in ("at", "until"):
                    an = ev.get(k)
                    if an and an["edge"].startswith("word_"):
                        new = amap.get(str(an["word_index"]))
                        if new is None:
                            errs.append(f"{key}: {s['id']} event {ev['channel']} anchored to word {an['word_index']} of {s['line_id']} "
                                        "has no anchor_map entry")
                        elif not 0 <= new < n:
                            errs.append(f"{key}: {s['id']} anchor_map {an['word_index']}->{new} out of range ({n} words)")
                        else:
                            an["word_index"] = new
    extra = set(loc["lines"]) - {l["id"] for b in ep["blocks"] for l in b["lines"]}
    if extra:
        errs.append(f"{key}: localized lines not in plan: {sorted(extra)}")
    if errs:
        raise StoryPipeError("LOCALIZATION_INVALID", f"{len(errs)} localization error(s) for {key}", details=errs)
    return out
