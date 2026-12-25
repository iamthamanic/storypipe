"""Per-shot event resolution, view-combination checks, contact phases, and occlusion."""
from __future__ import annotations

from .. import rigmotion as rm
from ..errors import StoryPipeError
from .occlusion import _check_combined_views, _check_grip, _check_view, _has_prop_anchor, _resolve_contact
from .staging import _eyes


def resolve_shot_events(shot, b, speaker, by_id, props, bg, bg_view, library, cov, where):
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
            from ..interact import parse_value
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

    return events
