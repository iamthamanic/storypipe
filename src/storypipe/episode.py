"""Episode plan (contract v3) loader: JSON-Schema validation + semantic/canon validation.
Canon rules come from the series project, never the engine. Older formats go through 'storypipe import'."""
from __future__ import annotations

from pathlib import Path

from .align import tokens
from .errors import StoryPipeError
from .util import load_json, require_major

SUPPORTED_EPISODE_MAJORS = {3}


def schema_errors(doc: dict, name: str) -> list[str]:
    from .contract import load_schema
    import jsonschema
    v = jsonschema.Draft202012Validator(load_schema(name))
    return [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in sorted(v.iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))]


def validate_plan_doc(ep: dict, project=None, library=None, registry=None, check_localizations=True) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) without raising. Localizations (3.1) are validated by deriving each language's plan."""
    try:
        require_major(ep, SUPPORTED_EPISODE_MAJORS, "episode plan")
    except StoryPipeError as e:
        hint = " (convert older files with 'storypipe import')" if str(ep.get("schema_version", "")).startswith("2") else ""
        return [e.message + hint], []
    errs = schema_errors(ep, "episode_plan")
    if errs:
        return errs, []
    warns = []
    cast = ep["cast"]
    if registry is None and project is not None:
        from .registry import Registry
        registry = Registry(project)
    for role, c in cast.items():
        if c.get("character") and registry is not None:
            if not registry.exists("characters", c["character"]):
                errs.append(f"cast/{role}: character '{c['character']}' not in character registry")
                continue
            ch = registry.character(c["character"])
            if ch["rig"] != c["rig"] or ch["species"] != c["species"]:
                errs.append(f"cast/{role}: rig/species {c['rig']}/{c['species']} contradict registered character "
                            f"{ch['character_id']} v{ch['version']} ({ch['rig']}/{ch['species']})")
        elif not c.get("character"):
            warns.append(f"cast/{role}: no 'character' binding (contract 3.1 recommends a registered character)")
    rigs = library.manifest.get("rigs", {}) if library is not None else None
    for role, c in cast.items():
        if rigs is not None:
            if c["rig"] not in rigs:
                errs.append(f"cast/{role}: unknown rig {c['rig']}")
            elif rigs[c["rig"]].get("species") != c["species"]:
                errs.append(f"cast/{role}: species {c['species']} contradicts rig {c['rig']} ({rigs[c['rig']].get('species')})")
    line_ids, shot_ids, lines = set(), set(), []
    for b in ep["blocks"]:
        roles = {}
        for a in b["actors"]:
            if a["role"] not in cast:
                errs.append(f"{b['id']}/{a['id']}: role {a['role']} not in cast")
            if a["role"] in roles:
                errs.append(f"{b['id']}: role {a['role']} appears twice in one block")
            roles[a["role"]] = a
        ids = [a["id"] for a in b["actors"]]
        if len(ids) != len(set(ids)):
            errs.append(f"{b['id']}: duplicate actor ids")
        if len(b["lines"]) != len(b["shots"]):
            errs.append(f"{b['id']}: contract 3.0 needs exactly one shot per line")
        bl = {l["id"]: l for l in b["lines"]}
        for l in b["lines"]:
            if l["id"] in line_ids:
                errs.append(f"duplicate line id {l['id']}")
            line_ids.add(l["id"])
            if l["speaker"] not in roles:
                if not (cast.get(l["speaker"]) or {}).get("offscreen"):
                    errs.append(f"{l['id']}: speaker {l['speaker']} not staged in block {b['id']}")
                elif l["speaker"] not in cast:
                    errs.append(f"{l['id']}: speaker {l['speaker']} not in cast")
            lines.append(l)
        for s in b["shots"]:
            if s["id"] in shot_ids:
                errs.append(f"duplicate shot id {s['id']}")
            shot_ids.add(s["id"])
            line = bl.get(s["line_id"])
            if line is None:
                errs.append(f"{s['id']}: line_id {s['line_id']} not in block")
                continue
            if s.get("focus") and s["focus"] not in roles and s["focus"] not in cast:
                errs.append(f"{s['id']}: focus {s['focus']} not staged in block")
            n = len(tokens(line["text"]))
            if s.get("captions"):
                pos = 0
                for c in s["captions"]:
                    if c["word_start"] != pos or not (1 <= c["word_end"] - c["word_start"] <= 5):
                        errs.append(f"{s['id']}: caption chunks must be contiguous word ranges of 1-5 words covering the line")
                        break
                    pos = c["word_end"]
                else:
                    if pos != n:
                        errs.append(f"{s['id']}: caption chunks cover {pos} of {n} words")
            for ev in s.get("events", []):
                for k in ("at", "until"):
                    an = ev.get(k)
                    if not an:
                        continue
                    if an["line_id"] != s["line_id"]:
                        errs.append(f"{s['id']}: event anchor must reference the shot's own line in contract 3.0")
                    if an["edge"].startswith("word_") and not (0 <= an.get("word_index", -1) < n):
                        errs.append(f"{s['id']}: event anchor word_index out of range (line has {n} words)")
                if ev["channel"] in ("expression", "pose", "body", "hand", "clip", "look") and ev.get("target") and ev["target"] not in ids:
                    errs.append(f"{s['id']}: event target {ev['target']} not in block")
                if ev["channel"] == "prop" and ev.get("target") not in {pr.get("instance") or pr["id"] for pr in b.get("props", [])}:
                    errs.append(f"{s['id']}: prop event target {ev.get('target')} is not a prop of the block")
            for c in s.get("cuts") or []:  # (3.3)
                an = c["at"]
                if an["line_id"] != s["line_id"]:
                    errs.append(f"{s['id']}: cut anchor must reference the shot's own line")
                if an["edge"].startswith("word_") and not (0 <= an.get("word_index", -1) < n):
                    errs.append(f"{s['id']}: cut anchor word_index out of range (line has {n} words)")
                if project is not None and c["camera"] not in project.data["director"]["cameras"]:
                    warns.append(f"{s['id']}: cut camera {c['camera']} is not a project preset (needs a substitution)")
    if check_localizations and ep.get("localizations"):
        from .localize import localize
        for lang in ep["localizations"]:
            try:
                sub = localize(ep, lang)
            except StoryPipeError as e:
                errs += [f"localizations/{lang}: {d}" for d in (e.details or [e.message])]
                continue
            e2, w2 = validate_plan_doc(sub, project, library, registry, check_localizations=False)
            errs += [f"localizations/{lang}: {x}" for x in e2]
            warns += [f"localizations/{lang}: {x}" for x in w2 if not x.startswith("cast/")]
    if project is not None:
        canon = project.data["canon"]
        if ep.get("localized_from"):
            loc_canon = (canon.get("localized") or {}).get(ep["language"])
            if loc_canon is None:
                warns.append(f"canon: no localized canon for '{ep['language']}' in project canon.localized; first/last-line canon not checked")
                canon = {}
            else:
                canon = loc_canon
        if ep.get("purpose") == "benchmark" and canon and (canon.get("required_first_lines") or canon.get("required_last_line")):
            warns.append("canon: purpose=benchmark, series first/last-line canon not enforced (not an episode)")
            canon = {}
        req = (canon.get("required_first_lines") if canon else None) or []
        got = [l["text"] for l in lines[: len(req)]]
        if req and got != req:
            errs.append(f"canon: first lines must be {req}, got {got}")
        last = canon.get("required_last_line") if canon else None
        if last and (not lines or lines[-1]["text"] != last):
            errs.append(f"canon: last line must be {last!r}")
    return errs, warns


def load_episode(path: Path, project=None, library=None, lang: str | None = None) -> tuple[dict, list[str]]:
    """Load + validate the authored plan; with lang, return the derived plan for that language."""
    ep = load_json(path)
    errs, warns = validate_plan_doc(ep, project, library)
    if not errs and lang:
        from .localize import localize
        ep = localize(ep, lang)
    if errs:
        raise StoryPipeError("EPISODE_INVALID", f"{len(errs)} episode plan error(s)", details=errs)
    return ep, warns


def episode_lines(ep: dict) -> list[dict]:
    return [dict(l, block_id=b["id"]) for b in ep["blocks"] for l in b["lines"]]
