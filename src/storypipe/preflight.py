"""Asset preflight: per required asset of an episode plan -> approved | present | compatible | missing.

approved   exact asset exists, hash verified, library status 'approved'
present    exact asset exists, hash verified, but not approved (draft/candidate) - renders, blocks 'final'
compatible requested item absent, but an explicit series substitution maps it to an existing asset/capability
           that matches rig + view (recorded; never silent)
missing    nothing usable - production is blocked (fail closed)
blocked    (voice rows) the voice cannot speak this language / provider blocked by policy / model missing / swap of an
           approved voice - production is blocked
"""
from __future__ import annotations

from .director import load_substitutions
from .errors import StoryPipeError

VISEMES = "XABCDEFGH"


def voice_rows(ep: dict, project, local_only=True, allow_remote=False) -> list[dict]:
    from .registry import Registry, resolve_role_voice
    from .voice import voice_checks
    reg = Registry(project)
    lang = ep.get("language") or "en"
    perf: dict = {}
    for b in ep["blocks"]:
        for l in b["lines"]:
            perf.setdefault(l["speaker"], set()).add(l.get("performance", "neutral"))
    rows = []
    for role in sorted(perf):
        rv = resolve_role_voice(ep, role, reg)
        r = {"requirement": f"voice/{role}/{lang}", "kind": "voice", "requested": {"role": role, "language": lang},
             "voice_id": rv["voice_id"], "source": rv["source"], "character": rv.get("character"), "shots": [], "optional": False,
             "checks": [], "warnings": rv["warnings"]}
        if rv["errors"]:
            r.update(status="blocked", reason="; ".join(rv["errors"]))
            rows.append(r)
            continue
        v = reg.voice(rv["voice_id"])
        r.update(voice_version=v["version"], provider=v["provider"], provider_voice=v.get("provider_voice"), voice_language=v["language"])
        checks = voice_checks(v, lang, project, sorted(perf[role]), local_only, allow_remote)
        r["checks"] = checks
        blocked = [c for c in checks if c["status"] == "blocked"]
        unsupported = [c for c in checks if c["status"] == "unsupported"]
        if blocked:
            r.update(status="blocked", reason="; ".join(c["reason"] for c in blocked))
        elif unsupported:
            r.update(status="compatible", reason="; ".join(c["reason"] for c in unsupported))
        else:
            ok = v["approval"]["status"] == "approved"
            r.update(status="approved" if ok else "present",
                     reason="voice approved" if ok else f"voice {v['approval']['status']} (not approved)")
        r["warnings"] += [c["reason"] for c in checks if c["status"] == "warning"]
        rows.append(r)
    return rows


def release_requirements(items, policy="strict"):
    """Keep availability distinct from creative approval. Strict unless explicitly opted in."""
    if policy not in ("strict", "verified_availability"):
        raise ValueError("unknown capability policy")
    capabilities, review = [], []
    for row in items:
        if row["status"] in ("approved", "optional_absent"):
            continue
        if (row["status"]=="present" and row.get("asset_id") is None
                and row["kind"] in ("camera","costume","pose")
                and row["requirement"].startswith(row["kind"]+"/")
                and row.get("reason") == f"renderer capability '{row.get('requested')}' available"):
            capabilities.append(row["requirement"])
        else:
            review.append(row["requirement"])
    return dict(policy=policy, available_capabilities=capabilities,
                outstanding=review+(capabilities if policy=="strict" else []))


def preflight(ep: dict, project, library, local_only=True, allow_remote=False, mode: str | None = None) -> dict:
    from .modes import resolve_mode
    mode_info = resolve_mode(project, episode=ep, cli_mode=mode, strict_requirements=True)
    subs = {(s["type"], s["requested"]): s for s in load_substitutions(project)}
    d = project.data["director"]
    rows: dict = {}

    def entry(aid):
        e = library.index.get(aid)
        if not e:
            return None
        try:
            library.resolve(aid)
        except StoryPipeError as err:
            return {"error": err.message, **e}
        return e

    def add(key, kind, requested, shot, exact_id=None, available=None, sub_type=None, sub_key=None, compat_check=None, optional=False):
        r = rows.get(key)
        if r:
            r["shots"].append(shot) if shot not in r["shots"] else None
            return
        r = {"requirement": key, "kind": kind, "requested": requested, "shots": [shot], "optional": optional}
        e = entry(exact_id) if exact_id else None
        if e and not e.get("error"):
            r.update(status="approved" if e["status"] == "approved" else "present", asset_id=exact_id, version=e["version"],
                     sha256=e["sha256"], asset_status=e["status"],
                     reason="exact asset, hash verified" + ("" if e["status"] == "approved" else f"; not approved (status {e['status']})"))
        elif e and e.get("error"):
            r.update(status="missing", asset_id=exact_id, reason=e["error"])
        elif available:
            r.update(status="present", asset_id=None, reason=f"renderer capability '{requested}' available")
        else:
            s = subs.get((sub_type or kind, sub_key or requested if isinstance(requested, str) else sub_key))
            if s is not None:
                use_id, ok, why = compat_check(s.get("use")) if compat_check else (None, True, "capability substitution")
                if ok:
                    ue = entry(use_id) if use_id else None
                    r.update(status="compatible", asset_id=use_id, version=ue and ue["version"], sha256=ue and ue["sha256"],
                             asset_status=ue and ue["status"], substitution=s,
                             reason=f"explicit substitution -> {s.get('use')} ({s.get('reason')}); {why}")
                else:
                    r.update(status="missing", reason=f"substitution {s.get('use')} not compatible: {why}")
            else:
                r.update(status="optional_absent" if optional else "missing",
                         reason=("optional; feature skipped" if optional else "no asset and no explicit substitution"))
        rows[key] = r

    cast = ep["cast"]
    for b in ep["blocks"]:
        bg, view = b["background"]["id"], b["background"].get("view", "establishing")
        roles = {a["role"]: a for a in b["actors"]}
        for line, shot in zip(b["lines"], b["shots"]):
            sid = shot["id"]
            def bg_compat(use, view=view):
                aid = f"background/{use}/{view}/back"
                return aid, library.has(aid), "same view"
            add(f"background/{bg}/{view}/back", "background", bg, sid, f"background/{bg}/{view}/back", compat_check=bg_compat)
            if library.has(f"background/{bg}/{view}/foreground"):
                add(f"background/{bg}/{view}/foreground", "background_layer", bg, sid, f"background/{bg}/{view}/foreground")
            cam = shot.get("camera") or d["default_camera"]
            add(f"camera/{cam}", "camera", cam, sid, available=cam in d["cameras"],
                compat_check=lambda use: (None, use in d["cameras"], "preset exists" if use in d["cameras"] else "preset missing"))
            for tr_fx in d["transition_effects"].get(shot.get("transition", "hard_cut"), []):
                add(f"effect/{tr_fx}", "effect", tr_fx, sid, f"effect/{tr_fx}")
            speaker = roles.get(line["speaker"])
            focus = roles.get(shot.get("focus"), speaker)
            for a in b["actors"]:
                rig_id = cast[a["role"]]["rig"]
                v = a["view"]
                pre = f"character/{rig_id}/{v}"
                add(f"{pre}/base", "body", {"rig": rig_id, "view": v}, sid, f"{pre}/base")
                rig = library.manifest["rigs"].get(rig_id, {})
                if v != "back":
                    for vis in VISEMES:
                        add(f"{pre}/mouth/{vis}", "mouth", {"rig": rig_id, "view": v, "viseme": vis}, sid, f"{pre}/mouth/{vis}")
                    add(f"{pre}/eyes/blink", "expression", {"rig": rig_id, "view": v, "expression": "blink"}, sid, f"{pre}/eyes/blink", optional=True)
                    if a is speaker:
                        want = line.get("performance", "neutral")
                    elif a is focus and shot.get("emotion"):
                        want = shot["emotion"]
                    else:
                        want = d["listener_expression"].get(rig_id, "neutral")
                    wants = [want] + [str(e["value"]) for e in shot.get("events", []) if e["channel"] == "expression" and (e.get("target") or (speaker["id"] if speaker else None)) == a["id"]]
                    for w in wants:
                        def ex_compat(use, pre=pre):
                            u = (use or "").split(":")[-1]
                            return f"{pre}/eyes/{u}", library.has(f"{pre}/eyes/{u}"), "same rig+view"
                        add(f"{pre}/eyes/{w}", "expression", {"rig": rig_id, "view": v, "expression": w}, sid, f"{pre}/eyes/{w}",
                            sub_key=f"{rig_id}:{w}", compat_check=ex_compat)
                poses = [((line.get("pose") if a is speaker else None) or a.get("pose") or "neutral")]
                poses += [str(e["value"]) for e in shot.get("events", []) if e["channel"] == "pose" and (e.get("target") or (speaker["id"] if speaker else None)) == a["id"]]
                for p in poses:
                    ok = p in rig.get("poses", ["neutral"])
                    add(f"pose/{rig_id}/{v}/{p}", "pose", p, sid, available=ok, sub_key=p,
                        compat_check=lambda use, rig=rig, pre=pre: (f"{pre}/base", use in rig.get("poses", ["neutral"]), f"pose '{use}' supported by {pre}/base"))
                c = a.get("costume", "role_default")
                add(f"costume/{rig_id}/{c}", "costume", c, sid, available=c in rig.get("costumes", ["role_default"]), sub_key=c,
                    compat_check=lambda use, rig=rig: (None, use in rig.get("costumes", ["role_default"]), "costume available on rig"))
            for p in b.get("props", []):
                pid, pv = p["id"], p.get("view", "front")
                add(f"prop/{pid}/{pv}", "prop", pid, sid, f"prop/{pid}/{pv}",
                    compat_check=lambda use, pv=pv: (f"prop/{use}/{pv}", library.has(f"prop/{use}/{pv}"), "same view"))
            for e in shot.get("events", []):
                if e["channel"] == "effect":
                    add(f"effect/{e['value']}", "effect", str(e["value"]), sid, f"effect/{e['value']}")
    from .splitscreen.detect import active as _split_active
    if _split_active(project, ep):
        edit = ep.get("source_edit") or {}
        mid = edit.get("media")
        key = f"source/{mid or '?'}"
        row = {"requirement": key, "kind": "source_media", "requested": mid, "shots": [], "optional": False}
        try:
            from .splitscreen.source import load_media
            if not mid:
                raise StoryPipeError("EDIT_INVALID", "source_edit.media is required")
            entry, _p = load_media(library, mid)
            row.update(status="approved" if entry.get("status") == "approved" else "present",
                       asset_id=entry["id"], sha256=entry["sha256"], version=entry["version"],
                       reason="source media present, hash verified")
        except StoryPipeError as e:
            row.update(status="missing", reason=e.message)
        rows[key] = row
    from .render3d import validate_optin_3d_hand_layers
    optin_3d = validate_optin_3d_hand_layers(ep, library.manifest)
    items = sorted(rows.values(), key=lambda r: r["requirement"]) + voice_rows(ep, project, local_only, allow_remote)
    counts = {}
    for r in items:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    blocking = [r for r in items if r["status"] in ("missing", "blocked")]
    release = release_requirements(items,project.data.get("capability_policy","strict"))
    return {"schema_version": "1.1", "kind": "storypipe.preflight", "episode_id": ep["episode_id"], "language": ep.get("language") or "en",
            "mode": mode_info["mode"], "mode_source": mode_info["source"],
            "counts": counts, "optin_3d": optin_3d,
            "render_ready": not blocking, "final_ready": not blocking and not release["outstanding"], "release_requirements": release,
            "blocking": [r["requirement"] for r in blocking], "items": items,
            "blocked_voices": [r["requirement"] + ": " + r["reason"] for r in items if r["kind"] == "voice" and r["status"] == "blocked"],
            "note": "render_ready allows draft ('present') and recorded substitutions ('compatible'); final_ready requires approved assets and the configured capability policy."}
