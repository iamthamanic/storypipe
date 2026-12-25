"""Episode-to-resolved-plan compiler and animation defaults."""
from __future__ import annotations

from .. import rigmotion as rm
from ..errors import StoryPipeError
from ..util import sha_json
from .events import resolve_shot_events
from .occlusion import _prop_occlusion, _secondary_fields, _view_fields
from .staging import Coverage, STAGING_DEFAULTS, _eyes, load_substitutions, solve_staging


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



def make_plan(ep: dict, project, library) -> dict:
    d = project.data["director"]
    cov = Coverage(load_substitutions(project))
    cams = d["cameras"]
    cast = ep["cast"]
    shots = []
    st_cfg = {**STAGING_DEFAULTS, **(d.get("staging") or {})}
    W, H = project.fmt["width"], project.fmt["height"]
    from ..splitscreen.detect import active as _split_active, cartoon_size as _cartoon_size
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
            events = resolve_shot_events(shot, b, speaker, by_id, props, bg, bg_view, library, cov, where)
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
