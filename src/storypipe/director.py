"""Stage 2 - resolution: episode plan (contract v3) + project presets + library -> resolved per-shot staging with
exact asset ids. Deterministic; no LLM decisions.

Missing coverage is fail-closed: every gap must be covered by an explicit substitution record in the series
project (substitutions file). Substitutions are recorded in the resolved plan and provenance; nothing is silently replaced.
"""
from __future__ import annotations

from . import rigmotion as rm
from .errors import StoryPipeError
from .util import load_json, require_major, sha_json

STAGING_DEFAULTS = {"enabled": True, "margin_px": 16, "max_overlap": 0.12, "min_scale_factor": 0.6,
                    "prop_head_cover_max": 0.25, "prop_body_cover_max": 0.45}


def load_substitutions(project) -> list[dict]:
    rel = project.data["paths"].get("substitutions")
    if not rel:
        return []
    d = load_json(project.file(rel))
    require_major(d, {1}, "substitutions")
    return d["substitutions"]


class Coverage:
    def __init__(self, subs):
        self.subs = {(s["type"], s["requested"]): s for s in subs}
        self.used, self.missing, self.warnings = {}, [], []

    def need(self, typ, requested, available: bool, where: str):
        """Return the value to use; register substitution or missing."""
        if available:
            return requested
        s = self.subs.get((typ, requested))
        if s is None:
            self.missing.append({"type": typ, "requested": requested, "where": where})
            return None
        key = f"{typ}:{requested}"
        u = self.used.setdefault(key, {**s, "where": []})
        u["where"].append(where)
        return s.get("use")


def _eyes(av, rig_id, want, cov, where):
    e = cov.need("expression", f"{rig_id}:{want}", want in av.get("eyes", {}), where)
    return e.split(":")[-1] if e else None


def _rect_cover(a, b):
    """fraction of rect b covered by rect a"""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return ix * iy / area


def solve_staging(block_id, actors: list[dict], library, W, H, cfg) -> list[dict]:
    """(0.3) generic world staging: keep every body inside the frame and limit body overlap by spreading x positions,
    then shrinking the block's actors if they cannot fit. Mutates actors (x, scale); returns correction records."""
    from .compose import body_box
    if not cfg.get("enabled", True) or not actors:
        return []
    m, ov = float(cfg.get("margin_px", 16)), float(cfg.get("max_overlap", 0.12))
    corr = []

    def ext(a):
        b = body_box(a, library.rig(a["rig"]), W, H)
        return b[0], b[2]
    order = sorted(actors, key=lambda a: (a["x"], a["instance_id"]))
    widths = [ext(a)[1] - ext(a)[0] for a in order]
    need = sum(widths) - ov * sum(min(widths[i], widths[i + 1]) for i in range(len(widths) - 1))
    avail = W - 2 * m
    if need > avail:
        k = max(float(cfg.get("min_scale_factor", 0.6)), avail / need)
        for a in order:
            corr.append({"block": block_id, "actor": a["instance_id"], "kind": "scale", "from": round(a["scale"], 4), "to": round(a["scale"] * k, 4)})
            a["scale"] *= k
    old = {a["instance_id"]: a["x"] for a in order}
    for _ in range(3):
        for i, a in enumerate(order):  # left -> right
            x0, x1 = ext(a)
            lo = m if i == 0 else ext(order[i - 1])[1] - ov * min(x1 - x0, ext(order[i - 1])[1] - ext(order[i - 1])[0])
            if x0 < lo:
                a["x"] += (lo - x0) / W
        for i in range(len(order) - 1, -1, -1):  # right -> left
            a = order[i]
            x0, x1 = ext(a)
            hi = W - m if i == len(order) - 1 else ext(order[i + 1])[0] + ov * min(x1 - x0, ext(order[i + 1])[1] - ext(order[i + 1])[0])
            if x1 > hi:
                a["x"] -= (x1 - hi) / W
    for a in order:  # (0.4.1) frame containment wins over the overlap limit: no body is ever pushed out of frame
        x0, x1 = ext(a)
        if x0 < m:
            a["x"] += (m - x0) / W
        elif x1 > W - m:
            a["x"] -= (x1 - (W - m)) / W
    for a in order:
        if abs(a["x"] - old[a["instance_id"]]) > 1e-6:
            a["x"] = round(a["x"], 5)
            corr.append({"block": block_id, "actor": a["instance_id"], "kind": "move_x", "from": round(old[a["instance_id"]], 5), "to": a["x"]})
    return corr


def make_plan(ep: dict, project, library) -> dict:
    d = project.data["director"]
    cov = Coverage(load_substitutions(project))
    cams = d["cameras"]
    cast = ep["cast"]
    shots = []
    st_cfg = {**STAGING_DEFAULTS, **(d.get("staging") or {})}
    W, H = project.fmt["width"], project.fmt["height"]
    from .splitscreen.detect import active as _split_active, cartoon_size as _cartoon_size
    if _split_active(project, ep):
        cs = _cartoon_size(project)
        if cs:
            W, H = cs
    corrections = []
    anim = resolve_animation(ep, project)
    for role, c in cast.items():  # retired rigs still render (old plans replay) but are flagged with their successor
        r = library.manifest.get("rigs", {}).get(c.get("rig"))
        if r and r.get("status") == "retired":
            cov.warnings.append(f"cast {role}: rig {c['rig']} is retired" + (f"; use {r['retired_by']}" if r.get("retired_by") else ""))
    for b in ep["blocks"]:
        staged = None
        bg_req = b["background"]["id"]
        bg_view = b["background"].get("view", "establishing")
        bg = cov.need("background", bg_req, library.has(f"background/{bg_req}/{bg_view}/back"), b["id"])
        roles = {a["role"]: a for a in b["actors"]}
        for line, shot in zip(b["lines"], b["shots"]):
            where = shot["id"]
            if line["speaker"] not in roles:
                if not cast.get(line["speaker"], {}).get("offscreen"):
                    raise StoryPipeError("SPEAKER_UNSTAGED", f"{where}: speaker {line['speaker']} not staged in block {b['id']}")
                speaker = {"id": f"off_{line['speaker']}", "role": line["speaker"], "offscreen": True}
            else:
                speaker = roles[line["speaker"]]
            if shot.get("focus") and shot["focus"] in roles:
                focus = roles[shot["focus"]]
            elif speaker.get("offscreen"):
                focus = next(iter(roles.values()))
            else:
                focus = speaker
            cam_req = shot.get("camera") or d["default_camera"]
            cam = cov.need("camera", cam_req, cam_req in cams, where)
            actors = []
            for a in sorted(b["actors"], key=lambda x: (x.get("z", 10), x["id"])):
                rig_id = cast[a["role"]]["rig"]
                rig = library.rig(rig_id)
                angle = a["view"]
                if angle not in rig["angles"]:
                    raise StoryPipeError("MISSING_VIEW", f"{where}: rig {rig_id} has no view {angle}")
                av = rig["angles"][angle]
                is_speaker = a["id"] == speaker["id"]
                if is_speaker:
                    want = line.get("performance", "neutral")
                    if want not in av.get("eyes", {}) and shot.get("emotion") in av.get("eyes", {}):
                        cov.warnings.append(f"{where}: performance {want} has no {rig_id} expression; shot emotion {shot['emotion']} used")
                        want = shot["emotion"]
                elif a["id"] == focus["id"] and shot.get("emotion"):
                    want = shot["emotion"]
                else:
                    want = d["listener_expression"].get(rig_id, "neutral")
                expr = _eyes(av, rig_id, want, cov, where) if angle != "back" else None
                outfits = rig.get("outfits") or {}
                outfit_req = (shot.get("outfits") or {}).get(a["role"]) or a.get("outfit") or cast[a["role"]].get("outfit")
                costume_req = a.get("costume", "role_default")
                if outfit_req is None and costume_req in outfits:  # (0.4) a costume name that is an outfit of the base rig
                    outfit_req = costume_req
                outfit = None
                if outfit_req:
                    outfit = cov.need("outfit", f"{rig_id}:{outfit_req}", outfit_req in outfits and angle in (outfits[outfit_req].get("views") or {}), where)
                    outfit = outfit.split(":")[-1] if outfit else None
                    costume = outfit
                else:
                    costume = cov.need("costume", costume_req, costume_req in rig.get("costumes", ["role_default"]), where)
                pose_req = (line.get("pose") if is_speaker else None) or a.get("pose") or "neutral"
                pose = cov.need("pose", pose_req, pose_req in rm.pose_names(rig), where)
                if angle != "back" and not av.get("mouths"):
                    raise StoryPipeError("MISSING_MOUTHS", f"{where}: {rig_id}/{angle} has no mouth set")
                actors.append({"instance_id": a["id"], "role": a["role"], "rig": rig_id, "angle": angle,
                               "x": a["position"][0], "ground_y": a["position"][1], "scale": a["scale"] * d["actor_scale"],
                               "z": a.get("z", 10), "expression": expr, "costume": costume, "pose": pose, **({"outfit": outfit} if outfit else {}),
                               "pose_requested": pose_req, "speaking": is_speaker, "look_at": a.get("look_at"),
                               "base": f"character/{rig_id}/{angle}/base",
                               **_view_fields(a, rig, rig_id, angle, where),
                               **_secondary_fields(a, rig, angle, anim, library, rig_id)})
            if staged is None:  # solve once per block (same staging for every shot of the block)
                corrections += solve_staging(b["id"], actors, library, W, H, {**st_cfg, **(b.get("staging") or {})})  # (3.4) block override
                staged = {x["instance_id"]: (x["x"], x["scale"]) for x in actors}
            else:
                for x in actors:
                    x["x"], x["scale"] = staged[x["instance_id"]]
            by_id = {x["instance_id"]: x for x in actors}
            props = []
            for p in b.get("props", []):
                pid, view = p["id"], p.get("view", "front")
                use = cov.need("prop", pid, library.has(f"prop/{pid}/{view}"), where)
                if use is None:
                    continue
                lay = dict(d["prop_layout"].get(pid) or {})
                if not lay:
                    cov.warnings.append(f"{where}: prop {pid} has no prop_layout; default hand-height placement used")
                    lay = {"attach": "speaker", "at": [235, 300], "scale": 0.6}
                if lay.get("attach") == "screen":
                    lay["space"] = "screen"
                for k in ("at", "scale", "z", "allow_cover"):  # (0.4) per-block layout overrides
                    if p.get(k) is not None:
                        lay[k] = p[k]
                if p.get("attach"):
                    lay["attach"] = "screen" if p["attach"] == "screen" else p["attach"]
                    if p["attach"] == "screen":
                        lay["space"] = "screen"
                row = {"asset_id": f"prop/{use}/{view}", "requested": pid, "layout": lay}
                if p.get("instance"):
                    row["prop_id"] = p["instance"]
                if p.get("held_by"):  # (0.4)
                    hb = p["held_by"]
                    if hb.get("actor") not in by_id:
                        raise StoryPipeError("PROP_HOLDER", f"{where}: prop {pid} held_by actor {hb.get('actor')} not in block")
                    row["held_by"] = {"actor": hb["actor"], "anchor": hb.get("anchor", "right_hand"), **({"grip": hb["grip"]} if hb.get("grip") else {})}
                props.append(row)
            if st_cfg.get("enabled", True):
                corrections += _prop_occlusion(shot["id"], speaker["id"], focus["id"], actors, props, library, W, H, st_cfg)
            fx = []
            tr = shot.get("transition", "hard_cut")
            for eff in d["transition_effects"].get(tr, []):
                use = cov.need("effect", eff, library.has(f"effect/{eff}"), where)
                if use:
                    fx.append(f"effect/{use}")
            events = []
            for i, ev in enumerate(shot.get("events", [])):
                e = dict(ev, index=i)
                ch = ev["channel"]
                if ch == "expression":
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: expression event target {ev.get('target')} not in block")
                    e["target"] = tgt["instance_id"]
                    av = library.rig(tgt["rig"])["angles"][tgt["angle"]]
                    e["value"] = _eyes(av, tgt["rig"], str(ev["value"]), cov, where)
                    if e["value"] is None:
                        continue
                    e["requested"] = str(ev["value"])
                    e["substituted"] = e["value"] != e["requested"]
                elif ch == "effect":
                    use = cov.need("effect", str(ev["value"]), library.has(f"effect/{ev['value']}"), where)
                    if use is None:
                        continue
                    e["value"] = f"effect/{use}"
                elif ch == "pose":
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    rig = library.rig(tgt["rig"])
                    e["value"] = cov.need("pose", str(ev["value"]), ev["value"] in rm.pose_names(rig), where)
                    e["target"] = tgt["instance_id"]
                    e["requested"] = str(ev["value"])
                    e["substituted"] = e["value"] != e["requested"]
                elif ch == "body":
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: body event target {ev.get('target')} not in block")
                    if str(ev["value"]) not in rm.MOTIONS:
                        raise StoryPipeError("EVENT_VALUE", f"{where}: unknown body motion {ev['value']} (known: {', '.join(rm.MOTIONS)})")
                    e["target"] = tgt["instance_id"]
                    if not rm.has_skeleton(library.rig(tgt["rig"])):
                        cov.warnings.append(f"{where}: body motion {ev['value']} on {tgt['rig']} without skeleton: whole-figure motion only")
                elif ch == "hand":
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: hand event target {ev.get('target')} not in block")
                    side, _, shape = str(ev["value"]).partition(":")
                    if side not in ("left", "right", "both") or not shape:
                        raise StoryPipeError("EVENT_VALUE", f"{where}: hand value must be left|right|both:<shape>, got {ev['value']}")
                    use = cov.need("hand", f"{tgt['rig']}:{shape}", library.has(f"character/{tgt['rig']}/hand/{shape}"), where)
                    if use is None:
                        continue
                    e["value"] = f"{side}:{use.split(':')[-1]}"
                    e["requested"] = str(ev["value"])
                    e["substituted"] = use.split(":")[-1] != shape
                    e["target"] = tgt["instance_id"]
                elif ch == "camera_zoom":
                    if not (0.5 <= float(ev["value"]) <= 3.0):
                        raise StoryPipeError("EVENT_VALUE", f"{where}: camera_zoom {ev['value']} outside 0.5-3.0")
                elif ch == "clip":  # (0.4) interaction clip = pose key sequence from rig 'clips'
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: clip event target {ev.get('target')} not in block")
                    rig = library.rig(tgt["rig"])
                    clips = rig.get("clips") or {}
                    if ev.get("keys"):  # (0.6) keys authored in the plan for this event (same key contract as rig clips)
                        use, cl = str(ev["value"]), {**(clips.get(ev["value"]) or {}), "keys": ev["keys"]}
                    else:
                        use = cov.need("clip", f"{tgt['rig']}:{ev['value']}", ev["value"] in clips, where)
                        if use is None:
                            continue
                        cl = dict(clips[use.split(":")[-1]])
                    missing = [k["pose"] for k in cl.get("keys", []) if k["pose"] not in rm.pose_names(rig)]
                    if missing:
                        raise StoryPipeError("CLIP_POSE", f"{where}: clip {ev['value']} uses poses not on {tgt['rig']}: {missing}")
                    kerr = rm.validate_keys(cl["keys"], set(rm.pose_names(rig)))
                    if kerr:
                        raise StoryPipeError("CLIP_KEYS", f"{where}: clip {ev['value']}: {'; '.join(kerr)}")
                    e.update(target=tgt["instance_id"], value=use.split(":")[-1], requested=str(ev["value"]),
                             keys=[{"pose": k["pose"], "frames": int(k.get("frames", 4)),
                                    **{f: k[f] for f in ("kind", "tween", "ease", "via", "moving_hold", "painted", "detach") if k.get(f) is not None}}
                                   for k in cl["keys"]], loop=bool(cl.get("loop")))
                    if ev.get("end") or cl.get("end"):
                        e["end"] = ev.get("end") or cl.get("end")
                    e["substituted"] = e["value"] != e["requested"]
                elif ch == "look":  # (0.4) gaze
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: look event target {ev.get('target')} not in block")
                    v = str(ev["value"])
                    if v not in ("left", "right", "up", "down", "camera", "away") and v not in by_id:
                        raise StoryPipeError("EVENT_VALUE", f"{where}: look value must be an actor id or left|right|up|down|camera|away, got {v}")
                    e["target"] = tgt["instance_id"]
                elif ch == "prop":  # (0.4) prop interaction
                    from .interact import parse_value
                    pv = parse_value(ev["value"])
                    pids = {(q.get("prop_id") or q["requested"]) for q in props}
                    if ev.get("target") not in pids:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: prop event target {ev.get('target')} is not a prop of block {b['id']}")
                    if pv["verb"] == "hold":
                        if pv["actor"] not in by_id:
                            raise StoryPipeError("EVENT_TARGET", f"{where}: prop hold actor {pv['actor']} not in block")
                        h = by_id[pv["actor"]]
                        hrig = library.rig(h["rig"])
                        if not _has_prop_anchor(hrig, h["angle"], pv["anchor"]):
                            raise StoryPipeError("PROP_ANCHOR", f"{where}: {h['rig']}/{h['angle']} has no anchor {pv['anchor']}")
                        if pv.get("grip"):
                            _check_grip(library, props, ev["target"], pv["grip"], where)
                elif ch == "view":  # (0.6) independent head / body views
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: view event target {ev.get('target')} not in block")
                    part, _, v = str(ev["value"]).rpartition(":")
                    if part not in ("", "head", "body"):
                        raise StoryPipeError("EVENT_VALUE", f"{where}: view value must be <view>, head:<view> or body:<view>, got {ev['value']}")
                    vrig = library.rig(tgt["rig"])
                    _check_view(vrig, tgt["rig"], v, where, head=part != "body")
                    combos = vrig.get("view_combinations") or {}
                    body_v, head_v = (v, tgt.get("head_view") or tgt["angle"]) if part == "body" else (tgt["angle"], v)
                    if part in ("head", "body") and head_v != body_v and head_v not in (combos.get(body_v) or []):
                        raise StoryPipeError("VIEW_COMBINATION", f"{where}: rig {tgt['rig']} does not allow head view {head_v} on "
                                                                 f"body view {body_v} (view_combinations)")
                    e["target"] = tgt["instance_id"]
                elif ch == "hold":  # (0.6) exact hold: freeze a channel group at the event start for the event window
                    if str(ev["value"]) not in ("body", "face", "camera", "all"):
                        raise StoryPipeError("EVENT_VALUE", f"{where}: hold value must be body | face | camera | all, got {ev['value']}")
                    if ev.get("target") is not None:
                        tgt = by_id.get(ev["target"])
                        if tgt is None:
                            raise StoryPipeError("EVENT_TARGET", f"{where}: hold event target {ev['target']} not in block")
                        e["target"] = tgt["instance_id"]
                elif ch == "contact":  # (0.7) declared contact phase, measured per frame by animqa (no constraint solver)
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    if tgt is None:
                        raise StoryPipeError("EVENT_TARGET", f"{where}: contact event target {ev.get('target')} not in block")
                    e["target"] = tgt["instance_id"]
                    e.update(_resolve_contact(str(ev["value"]), tgt, by_id, props, {"id": bg, "view": bg_view} if bg else None, b, library, where))
                elif ch == "sfx":  # (0.4) sound effect from the library (audio bus)
                    use = cov.need("sfx", str(ev["value"]), library.has(f"sfx/{ev['value']}"), where)
                    if use is None:
                        continue
                    e["requested"] = str(ev["value"])
                    e["value"] = f"sfx/{use}"
                elif ch in ("overlay", "shimmer", "sequence", "rhythm"):  # (0.9) split-screen / painted-rig events
                    if ev.get("target"):
                        tgt = by_id.get(ev["target"])
                        if tgt is None and ch != "sequence":
                            # sequence may target a prop id
                            pids = {(q.get("prop_id") or q["requested"]) for q in props}
                            if ev["target"] not in pids and ev["target"] not in by_id:
                                raise StoryPipeError("EVENT_TARGET", f"{where}: {ch} target {ev['target']} not in block")
                        elif tgt is not None:
                            e["target"] = tgt["instance_id"]
                    if ch == "overlay":
                        oid = str(ev["value"])
                        aid = oid if oid.startswith("overlay/") else f"overlay/{oid}"
                        if not library.has(aid) and not library.has(f"prop/{oid}/front"):
                            cov.need("overlay", oid, False, where)
                        e["value"] = aid if library.has(aid) else ev["value"]
                    if ch == "rhythm" and ev.get("sfx"):
                        use = cov.need("sfx", str(ev["sfx"]), library.has(f"sfx/{ev['sfx']}"), where)
                        if use:
                            e["sfx"] = f"sfx/{use}"
                events.append(e)
            # Validate combined active head:/body: view pairs across overlapping event windows in this shot.
            _check_combined_views(events, by_id, library, where)
            cuts = []
            for c in shot.get("cuts") or []:  # (0.4) several set-ups inside one line
                cc = cov.need("camera", c["camera"], c["camera"] in cams, where)
                if cc is None:
                    continue
                fo = roles.get(c.get("focus")) if c.get("focus") else None
                if c.get("focus") and fo is None:
                    raise StoryPipeError("EVENT_TARGET", f"{where}: cut focus {c['focus']} is not a role of block {b['id']}")
                cut_row = {"id": c.get("id"), "at": c["at"], "camera": cc, "camera_requested": c["camera"], "focus": fo and fo["id"],
                           **({"action": c["action"]} if c.get("action") else {})}
                for k in ("background", "actors", "hide_actors", "props", "region_camera", "transition", "transition_ms"):
                    if c.get(k) is not None:
                        cut_row[k] = c[k]
                if isinstance(cut_row.get("background"), dict) and cut_row["background"].get("id"):
                    bv = cut_row["background"].get("view", bg_view)
                    use_bg = cov.need("background", cut_row["background"]["id"],
                                      library.has(f"background/{cut_row['background']['id']}/{bv}/back"), where)
                    cut_row["background"] = {"id": use_bg, "requested": c["background"]["id"], "view": bv} if use_bg else None
                cuts.append(cut_row)
            shots.append({"shot_id": shot["id"], "block_id": b["id"], **({"cuts": cuts} if cuts else {}), "line_id": line["id"], "speaker": speaker["id"],
                          "focus": focus["id"], "after_pause_ms": line.get("after_pause_ms"), "camera": cam, "camera_requested": cam_req,
                          "transition": tr, "background": {"id": bg, "requested": bg_req, "view": bg_view} if bg else None,
                          **({"transition_ms": shot["transition_ms"]} if shot.get("transition_ms") is not None else {}),
                          **({"region_camera": shot["region_camera"]} if shot.get("region_camera") else {}),
                          **({"speaker_turns": line["speaker_turns"]} if line.get("speaker_turns") else {}),
                          "actors": actors, "props": props, "effects": fx, "events": events, "captions": shot.get("captions"),
                          "direction": b.get("direction", ""), "line_pose_requested": line.get("pose"),
                          **({"exposure": shot["exposure"]} if shot.get("exposure") else {}),
                          **({"line_action": line["action"]} if line.get("action") else {})})
    plan = {"schema_version": "1.0", "kind": "storypipe.resolved_plan", "episode_id": ep["episode_id"], "title": ep["title"],
            "shots": shots, "coverage": {"missing": cov.missing, "substitutions_used": list(cov.used.values()), "warnings": cov.warnings},
            "status": "blocked_missing_assets" if cov.missing else "planned"}
    if corrections:
        plan["staging_corrections"] = corrections
        plan["coverage"]["warnings"] += [f"staging: {c['block'] if 'block' in c else c['shot']} {c.get('actor') or c.get('prop')} {c['kind']} {c['from']} -> {c['to']}" for c in corrections]
    mot = {k: d[k] for k in ("pose_tween_frames", "talk_motion", "pose_ease", "prop_tween_frames") if k in d}
    if mot:
        plan["director"] = mot
    if anim:
        plan["animation"] = anim
    plan["coverage"]["warnings"] += overlap_warnings(ep, anim)
    plan["plan_sha256"] = sha_json({k: v for k, v in plan.items() if k != "plan_sha256"})
    return plan


ANIMATION_DEFAULTS = {"cut_policy": "continue", "key_swaps": "blend_half", "channel_order": "list", "secondary": False}
EXPOSURE_CHANNELS = ("body", "face", "camera")


def resolve_animation(ep: dict, project) -> dict:
    """(0.6, contract 3.6) animation control: project director.animation defaults overlaid by the plan's animation block.
    Empty (legacy behaviour, identical renders) unless either sets something."""
    base = (project.data["director"].get("animation") or {})
    a = {**base, **(ep.get("animation") or {}), "exposure": {**(base.get("exposure") or {}), **((ep.get("animation") or {}).get("exposure") or {})}}
    if not a["exposure"]:
        a.pop("exposure")
    for k, ok in (("cut_policy", ("continue", "snap")), ("key_swaps", ("blend_half", "at_key")), ("channel_order", ("list", "start"))):
        if a.get(k) is not None and a[k] not in ok:
            raise StoryPipeError("ANIMATION_CONTRACT", f"animation.{k} must be one of {', '.join(ok)}, got {a[k]!r}")
    for ch, n in (a.get("exposure") or {}).items():
        if ch not in EXPOSURE_CHANNELS or not isinstance(n, int) or not 1 <= n <= 24:
            raise StoryPipeError("ANIMATION_CONTRACT", f"animation.exposure.{ch} must be one of {EXPOSURE_CHANNELS} with 1-24 frames")
    return {k: v for k, v in a.items() if v != ANIMATION_DEFAULTS.get(k, object())}


def overlap_warnings(ep: dict, anim: dict) -> list[str]:
    """(0.6) list-order shadowing: with channel_order 'list' the event listed last wins while several events of one channel
    and target overlap. An event listed earlier but anchored later is then hidden for the overlap (Benchmark F F02.a6:
    the line-start expression listed after the word expression). Warn; resolution is unchanged unless channel_order is 'start'."""
    if anim.get("channel_order") == "start":
        return []
    out = []
    for b in ep["blocks"]:
        for sh in b["shots"]:
            evs = list(enumerate(sh.get("events", [])))
            for i, e in evs:
                for j, x in evs:
                    if j <= i or x["channel"] != e["channel"] or x.get("target") != e.get("target") or x["channel"] not in (
                            "expression", "hand", "look", "pose", "view"):
                        continue
                    ae, ax = e["at"], x["at"]
                    if ax.get("edge") == "start" and ae.get("edge") in ("word_start", "word_end") and "until" not in x \
                            and "duration_frames" not in x:
                        out.append(f"{sh['id']}: {x['channel']} event #{j} ({x['value']}, line start, open-ended) is listed after "
                                   f"#{i} ({e['value']}, word {ae.get('word_index')}) and hides it while both are active; list it "
                                   f"first or set animation.channel_order 'start'")
    return out


CONTACT_KINDS = ["grab", "carry", "place", "release", "tap", "scroll", "table", "hip", "seat", "foot", "touch"]


def _has_prop_anchor(rig: dict, angle: str, anchor: str) -> bool:
    """True if the rig can resolve a prop hold at `anchor` for `angle`.

    Accepts (in order): joint-hierarchy wrist (hand_r / right_hand / …), legacy skeleton.limbs hand ids,
    and explicit rig.anchors[name].at[angle]. Joint hands do not require a legacy anchors entry.
    """
    jn, _ = rm._hand_joint_names(anchor)
    joints = ((rig.get("skeleton") or {}).get("joints") or {})
    if jn and jn in joints:
        return True
    limbs = (rig.get("skeleton") or {}).get("limbs") or {}
    if isinstance(limbs, dict) and anchor in {ld.get("hand") for ld in limbs.values() if isinstance(ld, dict)}:
        return True
    return angle in (((rig.get("anchors") or {}).get(anchor) or {}).get("at") or {})


def _check_grip(library, props: list, pid: str, grip: str, where: str):
    row = next((q for q in props if (q.get("prop_id") or q["requested"]) == pid), None)
    grips = (library.get(row["asset_id"]).get("grips") or {}) if row else {}
    if grip not in grips:
        raise StoryPipeError("PROP_GRIP", f"{where}: prop {pid} has no grip {grip} (library props.<id>.views.<view>.grips: {sorted(grips)})")
    g = grips[grip]
    # (0.8.1 / SPX-06) optional grip class S/M/L vs declared diameter (±10 %)
    cls, dia = g.get("class"), g.get("diameter_px")
    class_px = {"S": 9.0, "M": 23.0, "L": 35.0}
    if cls in class_px and dia is not None:
        nom = class_px[cls]
        if abs(float(dia) - nom) > 0.10 * nom:
            raise StoryPipeError("PROP_GRIP_CLASS", f"{where}: grip {grip} class {cls} expects diameter ~{nom}px (±10 %), got {dia}")


def _resolve_contact(value: str, actor: dict, by_id: dict, props: list, bg, block: dict, library, where: str) -> dict:
    """(0.7) contact value '<anchor>@<target>': anchor = a landmark of the target actor (hand id, rig anchor, hip, neck,
    ground, joint:<name>, walk-cycle foot); target = prop:<id> (its grip point) | bg:<contact point of the background view>
    (world px, resolved here) | ground (the actor's ground line) | <actor id>:<landmark>.
    (0.8.1 / SPX-13) prop:<id>:seat uses the prop view's seat_surface (y + x span) as target_xy at seat centre."""
    anchor, sep, target = value.partition("@")
    if not sep or not anchor or not target:
        raise StoryPipeError("EVENT_VALUE", f"{where}: contact value must be <anchor>@<target>, got {value!r}")
    out = {"contact_anchor": f"{actor['instance_id']}:{anchor}"}
    kind, _, rest = target.partition(":")
    if kind == "prop":
        bits = rest.split(":")
        pid = bits[0]
        row = next((q for q in props if (q.get("prop_id") or q["requested"]) == pid), None)
        if row is None:
            raise StoryPipeError("EVENT_TARGET", f"{where}: contact target prop {pid} is not a prop of block {block['id']}")
        if len(bits) > 1 and bits[1] == "seat":  # SPX-13 seat_surface on the prop view
            meta = library.get(row["asset_id"]) or {}
            seat = meta.get("seat_surface")
            if not seat or seat.get("y") is None:
                raise StoryPipeError("SEAT_SURFACE", f"{where}: prop {pid} has no seat_surface {{y, x:[lo,hi]}} on its view")
            xs = seat.get("x") or [0, 0]
            # Prop-local seat centre; world conversion uses the prop transform at measure time
            # (layout scale/translate, hold/place). Diagnostic contact vs enforced motion vs sit pose
            # are distinct — target_xy alone is not a solver constraint.
            local = [(float(xs[0]) + float(xs[1])) / 2.0, float(seat["y"])]
            out.update(contact_target=f"prop:{pid}:seat",
                       seat_local=local,
                       target_xy=local,  # provisional; timeline/produce rewrite to world via prop matrix
                       kind=out.get("kind") or "seat",
                       contact_role="diagnostic")
        else:
            out["contact_target"] = f"prop:{pid}"
    elif kind == "bg":
        pts = (library.get(f"background/{bg['id']}/{bg['view']}/back").get("contacts") or {}) if bg else {}
        if rest not in pts:
            raise StoryPipeError("EVENT_TARGET", f"{where}: background has no contact point {rest} (library backgrounds.<id>.contacts.<view>)")
        out.update(contact_target=f"bg:{rest}", target_xy=[float(v) for v in pts[rest]])
    elif target == "ground":
        out["contact_target"] = f"{actor['instance_id']}:ground_line"
    elif kind in by_id and rest:
        out["contact_target"] = f"{kind}:{rest}"
    else:
        raise StoryPipeError("EVENT_VALUE", f"{where}: contact target must be prop:<id>[:seat] | bg:<point> | ground | <actor>:<landmark>, got {target!r}")
    return out


def _view_event_span(ev: dict) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Return a comparable (start, end) symbolic key for view event overlap checks within a shot."""
    at = ev.get("at") or {}
    end = ev.get("until") or ev.get("end")
    edge_rank = {"start": 0, "word_start": 1, "word_end": 2, "end": 3}
    s_edge = str(at.get("edge") or "start")
    s_wi = int(at.get("word_index") or 0)
    s_off = int(at.get("offset_ms") or 0)
    s_key = (edge_rank.get(s_edge, 0), s_wi, s_off)
    if isinstance(end, dict):
        e_edge = str(end.get("edge") or "end")
        e_wi = int(end.get("word_index") or 999999)
        e_off = int(end.get("offset_ms") or 0)
        e_key = (edge_rank.get(e_edge, 3), e_wi, e_off)
    elif ev.get("duration_frames") is not None and s_edge == "word_start":
        e_key = (s_key[0] + 1, s_wi, s_off)
    else:
        # Unbounded view event stays active until the end of the shot.
        e_key = (9, 999999, 0)
    return s_key, e_key


def _check_combined_views(events: list[dict], by_id: dict, library, where: str) -> None:
    """Fail planning when overlapping head:/body: view events form an unsupported view_combinations pair."""
    by_actor: dict[str, list[tuple[str, str, tuple, tuple]]] = {}
    for ev in events:
        if ev.get("channel") != "view":
            continue
        tgt_id = ev.get("target")
        if not tgt_id:
            continue
        part, _, v = str(ev.get("value", "")).rpartition(":")
        if part not in ("head", "body"):
            continue
        s_key, e_key = _view_event_span(ev)
        by_actor.setdefault(tgt_id, []).append((part, v, s_key, e_key))
    actor_by_iid = {a["instance_id"]: a for a in by_id.values()}
    for iid, items in by_actor.items():
        tgt = actor_by_iid.get(iid)
        if not tgt:
            continue
        vrig = library.rig(tgt["rig"])
        combos = vrig.get("view_combinations") or {}
        heads = [(v, s, e) for p, v, s, e in items if p == "head"]
        bodies = [(v, s, e) for p, v, s, e in items if p == "body"]
        for bv, bs, be in bodies:
            for hv, hs, he in heads:
                if bs < he and hs < be and hv != bv and hv not in (combos.get(bv) or []):
                    raise StoryPipeError(
                        "VIEW_COMBINATION",
                        f"{where}: rig {tgt['rig']} does not allow overlapping head:{hv} on body:{bv} (view_combinations)",
                    )


def _check_view(rig: dict, rig_id: str, view: str, where: str, head: bool = False):
    if view not in rig["angles"]:
        raise StoryPipeError("MISSING_VIEW", f"{where}: rig {rig_id} has no view {view} (needed before render)")


def _view_fields(a: dict, rig: dict, rig_id: str, angle: str, where: str) -> dict:
    """(0.6) blocks[].actors[].head_view: a head drawn from another view of the same rig. The rig must list the combination in
    view_combinations {body_view: [head views]} (an unlisted combination is a planning error, not a silent mix)."""
    hv = a.get("head_view")
    if not hv or hv == angle:
        return {}
    _check_view(rig, rig_id, hv, where, head=True)
    allowed = (rig.get("view_combinations") or {}).get(angle) or []
    if hv not in allowed:
        raise StoryPipeError("VIEW_COMBINATION", f"{where}: rig {rig_id} does not allow head view {hv} on body view {angle} "
                                                 f"(rig view_combinations.{angle} = {allowed})")
    return {"head_view": hv}


def _secondary_fields(a: dict, rig: dict, angle: str, anim: dict, library, rig_id: str) -> dict:
    """(0.6) when animation.secondary is on, copy the data the timeline needs for the secondary pass (rig joints with a
    secondary spec, facing of the view, torso/head/root of every pose) into the resolved actor. Off by default."""
    if not anim.get("secondary") or a.get("secondary") is False:
        return {}
    joints = {n: j["secondary"] for n, j in ((rig.get("skeleton") or {}).get("joints") or {}).items() if j.get("secondary")}
    if not joints:
        return {}
    from .svgsafe import read_svg
    W = rm.file_wrapper(read_svg(library.resolve(f"character/{rig_id}/{angle}/base")[1]))
    poses = {n: {k: v for k, v in (rm.pose_spec(rig, n, angle) or {}).items() if k in ("torso", "head", "root")}
             for n in rm.pose_names(rig)}
    return {"secondary": {"joints": joints, "facing": rm.facing_of(rig, angle, W), "poses": poses}}


def _prop_occlusion(shot_id, speaker_id, focus_id, actors, props, library, W, H, cfg) -> list[dict]:
    """(0.3) a front world prop that hides another actor's head (or most of its body) is drawn behind all actors."""
    from .compose import body_box, head_box, prop_matrix
    out = []
    by_id = {a["instance_id"]: a for a in actors}
    sh = {"speaker": speaker_id, "focus": focus_id}
    for p in props:
        lay = p["layout"]
        if lay.get("space") == "screen" or lay.get("z", "front") in ("behind", "back", "foreground") or lay.get("allow_cover"):
            continue
        _, sc, tx, ty = prop_matrix(p, sh, library, W, H, by_id)
        vb = library.get(p["asset_id"])["viewBox"]
        pb = [tx + vb[0] * sc, ty + vb[1] * sc, tx + (vb[0] + vb[2]) * sc, ty + (vb[1] + vb[3]) * sc]
        who = lay.get("attach", "speaker")
        owner = speaker_id if who == "speaker" else focus_id if who == "focus" else who
        for a in actors:
            if a["instance_id"] == owner:
                continue
            rig = library.rig(a["rig"])
            hc = _rect_cover(pb, head_box(a, rig, W, H))
            bc = _rect_cover(pb, body_box(a, rig, W, H))
            if hc > cfg["prop_head_cover_max"] or bc > cfg["prop_body_cover_max"]:
                p["layout"] = {**lay, "z": "back"}
                out.append({"shot": shot_id, "prop": p["requested"], "kind": "z_back", "from": lay.get("z", "front"), "to": "back",
                            "covers": a["instance_id"], "head_cover": round(hc, 3), "body_cover": round(bc, 3)})
                break
    return out


def required_asset_ids(plan: dict, library) -> list[str]:
    ids = set()
    for s in plan["shots"]:
        if s["background"]:
            for layer in ("back", "foreground"):
                aid = f"background/{s['background']['id']}/{s['background']['view']}/{layer}"
                if library.has(aid):
                    ids.add(aid)
        for a in s["actors"]:
            ids.add(a["base"])
            if a["angle"] != "back":
                pre = f"character/{a['rig']}/{a['angle']}"
                ids.add(f"{pre}/eyes/{a['expression']}")
                for v in library.rig(a["rig"])["angles"][a["angle"]]["mouths"]:
                    ids.add(f"{pre}/mouth/{v}")
                for mset, vs in (library.rig(a["rig"])["angles"][a["angle"]].get("mouth_sets") or {}).items():  # (0.4.5)
                    for v in vs:
                        ids.add(f"{pre}/mouthset/{mset}/{v}")
                if library.has(f"{pre}/eyes/blink"):
                    ids.add(f"{pre}/eyes/blink")
        for p in s["props"]:
            ids.add(p["asset_id"])
        ids.update(s["effects"])
        for e in s.get("events", []):
            if e["channel"] == "effect":
                ids.add(e["value"])
            if e["channel"] == "expression":
                a = next(x for x in s["actors"] if x["instance_id"] == e["target"])
                ids.add(f"character/{a['rig']}/{a['angle']}/eyes/{e['value']}")
            if e["channel"] == "hand":
                a = next(x for x in s["actors"] if x["instance_id"] == e["target"])
                ids.add(f"character/{a['rig']}/hand/{e['value'].split(':')[-1]}")
        for e in s.get("events", []):
            if e["channel"] == "sfx":
                ids.add(e["value"])
        for a in s["actors"]:  # (0.6) head / body views used by head_view and view events
            views = {a.get("head_view")} | {str(e["value"]).rpartition(":")[2] for e in s.get("events", [])
                                            if e["channel"] == "view" and e["target"] == a["instance_id"]}
            av = library.rig(a["rig"])["angles"]
            for v in sorted(x for x in views if x and x != a["angle"]):
                ids.add(f"character/{a['rig']}/{v}/base")
                if v != "back":
                    pre = f"character/{a['rig']}/{v}"
                    ids.add(f"{pre}/eyes/{a['expression']}")
                    ids.update(f"{pre}/mouth/{m}" for m in av[v]["mouths"])
        for a in s["actors"]:  # (0.4) outfit layers and drawing variants
            rig = library.rig(a["rig"])
            if a.get("outfit"):
                for nm in rm.outfit_art_names(rig, a["outfit"], a["angle"]):
                    if nm.startswith("variant:"):
                        # SPX-21: character/{rig}/outfit/{outfit}/{angle}/variant/{part}/{variant}
                        _, rest = nm.split(":", 1)
                        aid = f"character/{a['rig']}/outfit/{a['outfit']}/{a['angle']}/variant/{rest}"
                    else:
                        aid = f"character/{a['rig']}/outfit/{a['outfit']}/{a['angle']}/{nm}"
                    if library.has(aid):
                        ids.add(aid)
            names = {a.get("pose")} | {e["value"] for e in s.get("events", []) if e["channel"] == "pose" and e["target"] == a["instance_id"]}
            names |= {k["pose"] for e in s.get("events", []) if e["channel"] == "clip" and e["target"] == a["instance_id"] for k in e.get("keys", [])}
            variants = {(pt, v) for nm in names for pt, v in (rm.pose_spec(rig, nm, a["angle"]).get("parts") or {}).items()}
            if any(e["channel"] == "body" and e["value"] == "walk" and e["target"] == a["instance_id"] for e in s.get("events", [])):
                cyc = (rig.get("cycles") or {}).get("walk") or {}
                variants |= {(cyc.get("part", "legs"), v) for v in cyc.get("variants", [])}
            for pt, v in variants:
                aids = []
                if a.get("outfit"):
                    ov = rm.outfit_part_variant(rig, a["outfit"], a["angle"], pt, v)
                    if ov:
                        aids.append(f"character/{a['rig']}/outfit/{a['outfit']}/{a['angle']}/variant/{pt}/{v}")
                    elif ov == "":
                        continue  # hide — no asset required
                aids.extend((f"character/{a['rig']}/{a['angle']}/part/{pt}/{v}", f"character/{a['rig']}/part/{pt}/{v}"))
                for aid in aids:
                    if library.has(aid):
                        ids.add(aid)
                        break
        for a in s["actors"]:  # hand glyphs referenced by pose specs, attachment art
            rig = library.rig(a["rig"])
            for nm, att in (rig.get("attachments") or {}).items():
                vs = (att.get("views") or {}).get(a["angle"]) or {}
                if vs and not vs.get("hidden") and library.has(f"character/{a['rig']}/attachment/{nm}"):
                    ids.add(f"character/{a['rig']}/attachment/{nm}")
            if isinstance(rig.get("poses"), dict):
                names = {a.get("pose")} | {e["value"] for e in s.get("events", []) if e["channel"] == "pose" and e["target"] == a["instance_id"]}
                names |= {k["pose"] for e in s.get("events", []) if e["channel"] == "clip" and e["target"] == a["instance_id"] for k in e.get("keys", [])}
                for nm in names:
                    for shape in (rm.pose_spec(rig, nm, a["angle"]).get("hands") or {}).values():
                        if library.has(f"character/{a['rig']}/hand/{shape}"):
                            ids.add(f"character/{a['rig']}/hand/{shape}")
    return sorted(ids)
