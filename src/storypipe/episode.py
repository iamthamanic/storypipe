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


def validate_plan_doc(ep: dict, project=None, library=None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) without raising."""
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
                errs.append(f"{l['id']}: speaker {l['speaker']} not staged in block {b['id']}")
            lines.append(l)
        for s in b["shots"]:
            if s["id"] in shot_ids:
                errs.append(f"duplicate shot id {s['id']}")
            shot_ids.add(s["id"])
            line = bl.get(s["line_id"])
            if line is None:
                errs.append(f"{s['id']}: line_id {s['line_id']} not in block")
                continue
            if s.get("focus") and s["focus"] not in roles:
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
                if ev["channel"] in ("expression", "pose") and ev.get("target") and ev["target"] not in ids:
                    errs.append(f"{s['id']}: event target {ev['target']} not in block")
    if project is not None:
        canon = project.data["canon"]
        req = canon.get("required_first_lines") or []
        got = [l["text"] for l in lines[: len(req)]]
        if req and got != req:
            errs.append(f"canon: first lines must be {req}, got {got}")
        last = canon.get("required_last_line")
        if last and (not lines or lines[-1]["text"] != last):
            errs.append(f"canon: last line must be {last!r}")
    return errs, warns


def load_episode(path: Path, project=None, library=None) -> tuple[dict, list[str]]:
    ep = load_json(path)
    errs, warns = validate_plan_doc(ep, project, library)
    if errs:
        raise StoryPipeError("EPISODE_INVALID", f"{len(errs)} episode plan error(s)", details=errs)
    return ep, warns


def episode_lines(ep: dict) -> list[dict]:
    return [dict(l, block_id=b["id"]) for b in ep["blocks"] for l in b["lines"]]
