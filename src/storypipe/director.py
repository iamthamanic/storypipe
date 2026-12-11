"""Stage 2 - resolution: episode plan (contract v3) + project presets + library -> resolved per-shot staging with
exact asset ids. Deterministic; no LLM decisions.

Missing coverage is fail-closed: every gap must be covered by an explicit substitution record in the series
project (substitutions file). Substitutions are recorded in the resolved plan and provenance; nothing is silently replaced.
"""
from __future__ import annotations

from .errors import StoryPipeError
from .util import load_json, require_major, sha_json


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


def make_plan(ep: dict, project, library) -> dict:
    d = project.data["director"]
    cov = Coverage(load_substitutions(project))
    cams = d["cameras"]
    cast = ep["cast"]
    shots = []
    for b in ep["blocks"]:
        bg_req = b["background"]["id"]
        bg_view = b["background"].get("view", "establishing")
        bg = cov.need("background", bg_req, library.has(f"background/{bg_req}/{bg_view}/back"), b["id"])
        roles = {a["role"]: a for a in b["actors"]}
        for line, shot in zip(b["lines"], b["shots"]):
            where = shot["id"]
            speaker = roles[line["speaker"]]
            focus = roles.get(shot.get("focus"), speaker)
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
                costume_req = a.get("costume", "role_default")
                costume = cov.need("costume", costume_req, costume_req in rig.get("costumes", ["role_default"]), where)
                pose_req = (line.get("pose") if is_speaker else None) or a.get("pose") or "neutral"
                pose = cov.need("pose", pose_req, pose_req in rig.get("poses", ["neutral"]), where)
                if angle != "back" and not av.get("mouths"):
                    raise StoryPipeError("MISSING_MOUTHS", f"{where}: {rig_id}/{angle} has no mouth set")
                actors.append({"instance_id": a["id"], "role": a["role"], "rig": rig_id, "angle": angle,
                               "x": a["position"][0], "ground_y": a["position"][1], "scale": a["scale"] * d["actor_scale"],
                               "z": a.get("z", 10), "expression": expr, "costume": costume, "pose": pose,
                               "pose_requested": pose_req, "speaking": is_speaker, "look_at": a.get("look_at"),
                               "base": f"character/{rig_id}/{angle}/base"})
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
                if p.get("attach"):
                    lay["attach"] = "screen" if p["attach"] == "screen" else p["attach"]
                    if p["attach"] == "screen":
                        lay["space"] = "screen"
                props.append({"asset_id": f"prop/{use}/{view}", "requested": pid, "layout": lay})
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
                elif ch == "effect":
                    use = cov.need("effect", str(ev["value"]), library.has(f"effect/{ev['value']}"), where)
                    if use is None:
                        continue
                    e["value"] = f"effect/{use}"
                elif ch == "pose":
                    tgt = by_id.get(ev.get("target") or speaker["id"])
                    rig = library.rig(tgt["rig"])
                    e["value"] = cov.need("pose", str(ev["value"]), ev["value"] in rig.get("poses", ["neutral"]), where)
                    e["target"] = tgt["instance_id"]
                elif ch == "camera_zoom":
                    if not (0.5 <= float(ev["value"]) <= 3.0):
                        raise StoryPipeError("EVENT_VALUE", f"{where}: camera_zoom {ev['value']} outside 0.5-3.0")
                events.append(e)
            shots.append({"shot_id": shot["id"], "block_id": b["id"], "line_id": line["id"], "speaker": speaker["id"],
                          "focus": focus["id"], "after_pause_ms": line.get("after_pause_ms"), "camera": cam, "camera_requested": cam_req,
                          "transition": tr, "background": {"id": bg, "requested": bg_req, "view": bg_view} if bg else None,
                          "actors": actors, "props": props, "effects": fx, "events": events, "captions": shot.get("captions"),
                          "direction": b.get("direction", ""), "line_pose_requested": line.get("pose")})
    plan = {"schema_version": "1.0", "kind": "storypipe.resolved_plan", "episode_id": ep["episode_id"], "title": ep["title"],
            "shots": shots, "coverage": {"missing": cov.missing, "substitutions_used": list(cov.used.values()), "warnings": cov.warnings},
            "status": "blocked_missing_assets" if cov.missing else "planned"}
    plan["plan_sha256"] = sha_json({k: v for k, v in plan.items() if k != "plan_sha256"})
    return plan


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
    return sorted(ids)
