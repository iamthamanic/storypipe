"""Importers into the one production format (episode_plan v3). The renderer never reads the source formats.

episode-v2           StoryPipe v4 handoff episodes/*.json (schema_version '2.x-draft')
katulu-authoring-v1  katulu-scriptwriter director_plan.json; needs the matching episode.json (v2) for dialogue
Every dropped or transformed field is listed in plan.source.import_report so nothing changes silently.
"""
from __future__ import annotations

from .errors import StoryPipeError
from .util import require_major, sha_json

V2_SHOT_DROPPED = ("angle", "action", "duration_source", "caption_mode", "status", "draft_start_s", "draft_end_s")
CHANNEL_MAP = {"expression": "expression", "pose": "pose", "effect": "effect", "scale": "camera_zoom", "cut_to_black": "cut_to_black"}


def from_episode_v2(doc: dict) -> tuple[dict, list[str]]:
    require_major(doc, {2}, "episode v2")
    report = []
    cast = {}
    blocks = []
    for b in doc["blocks"]:
        actors = []
        for a in b["actors"]:
            c = {"rig": a["rig"], "species": a["species"], "voice_profile": a["role"]}
            if a["role"] in cast and cast[a["role"]] != c:
                raise StoryPipeError("IMPORT_CONFLICT", f"role {a['role']} bound to two rigs")
            cast[a["role"]] = c
            act = {"id": a["id"], "role": a["role"], "view": a["angle"], "position": [a["x"], a["ground_y"]], "scale": a["scale"],
                   "z": a.get("z", 10), "costume": a.get("costume", "role_default"), "pose": a.get("pose", "neutral")}
            if a.get("look_at"):
                act["look_at"] = a["look_at"]
            actors.append(act)
        if b.get("camera"):
            report.append(f"{b['id']}: block-level camera '{b['camera']}' dropped (shots carry the camera)")
        lines = []
        for l in b["lines"]:
            nl = {k: l[k] for k in ("id", "speaker", "text") }
            for k in ("performance", "pose", "after_pause_ms"):
                if k in l:
                    nl[k] = l[k]
            lines.append(nl)
        shots = []
        for s in b["shots"]:
            ns = {k: s[k] for k in ("id", "line_id", "camera") if k in s}
            for k in ("focus", "transition", "emotion"):
                if k in s:
                    ns[k] = s[k]
            dropped = [k for k in V2_SHOT_DROPPED if k in s]
            if any(k.startswith("draft_") for k in dropped):
                report.append(f"{s['id']}: estimated times draft_start_s/draft_end_s dropped (timeline comes from generated audio)")
            if "angle" in s:
                focus = next((a for a in b["actors"] if a["role"] == s.get("focus")), None)
                if focus and focus["angle"] != s["angle"]:
                    report.append(f"{s['id']}: shot angle {s['angle']} differs from staged view {focus['angle']} of {focus['id']}; staged view kept")
            shots.append(ns)
        blocks.append({"id": b["id"], "background": {"id": b["background"], "view": "establishing"}, "direction": b.get("direction", ""),
                       "actors": actors, "props": [{"id": p} for p in b.get("props", [])], "lines": lines, "shots": shots})
    plan = {"schema_version": "3.0", "kind": "storypipe.episode_plan", "episode_id": doc["episode_id"], "title": doc["title"],
            "language": doc.get("language", "en"), "status": doc.get("status", "imported"), "cast": cast, "blocks": blocks,
            "source": {"importer": "episode-v2", "source_sha256": sha_json(doc), "source_schema_version": doc["schema_version"],
                       "import_report": report}}
    return plan, report


def from_katulu_authoring_v1(director: dict, episode: dict) -> tuple[dict, list[str]]:
    if director.get("schema_version") != "katulu-authoring-v1":
        raise StoryPipeError("IMPORT_FORMAT", "director plan schema_version must be katulu-authoring-v1")
    plan, report = from_episode_v2(episode)
    if director["episode_id"] != plan["episode_id"]:
        raise StoryPipeError("IMPORT_CONFLICT", "director plan and episode have different episode_id")
    shots = {s["id"]: s for b in plan["blocks"] for s in b["shots"]}
    for ds in director["shots"]:
        s = shots.get(ds["shot_id"])
        if s is None:
            report.append(f"{ds['shot_id']}: not in episode; ignored")
            continue
        if len(ds.get("line_ids", [])) > 1:
            raise StoryPipeError("IMPORT_UNSUPPORTED", f"{ds['shot_id']}: multiple lines per shot not supported in contract 3.0")
        caps = [c for c in ds.get("captions", []) if c["line_id"] == s["line_id"]]
        if caps:
            s["captions"] = [{"word_start": c["word_start"], "word_end": c["word_end"],
                              "emphasis": "punch" if c.get("emphasis") == "punch" else "normal"} for c in caps]
        evs = []
        for e in ds.get("events", []):
            ch = CHANNEL_MAP.get(e["channel"])
            if ch is None:
                report.append(f"{ds['shot_id']}: event channel '{e['channel']}' unsupported; dropped")
                continue
            at = dict(e["at"])
            if at.get("line_id") != s["line_id"]:
                report.append(f"{ds['shot_id']}: event anchored to another line; dropped")
                continue
            ne = {"at": {k: at[k] for k in ("line_id", "edge", "word_index", "offset_frames") if k in at}, "channel": ch, "value": e["value"]}
            if e.get("target"):
                ne["target"] = e["target"]
            if e.get("duration_frames"):
                ne["duration_frames"] = e["duration_frames"]
            if e.get("easing") not in (None, "step"):
                report.append(f"{ds['shot_id']}: easing '{e['easing']}' not supported; step used")
            if ch == "expression" and e.get("target") and at.get("edge") == "word_start" and at.get("word_index") == 0:
                pass
            evs.append(ne)
        if evs:
            s["events"] = evs
        cam = ds.get("camera", {})
        if cam.get("size") and cam["size"] != s.get("camera"):
            report.append(f"{ds['shot_id']}: director camera size {cam['size']} replaces episode camera {s.get('camera')}")
            s["camera"] = cam["size"]
        for k in ("center", "scale", "transition_frames", "angle"):
            if k in cam and cam[k] not in (None, 0, 1.0, "eye"):
                report.append(f"{ds['shot_id']}: camera.{k}={cam[k]} not representable (project presets frame shots); dropped")
        for a in ds.get("actors", []):
            if a.get("body_view") != a.get("head_view"):
                report.append(f"{ds['shot_id']}/{a['instance_id']}: separate head_view not supported; body_view used")
            for h in ("left_hand", "right_hand"):
                if a.get(h):
                    report.append(f"{ds['shot_id']}/{a['instance_id']}: {h}={a[h]} dropped (no hand rigs in v0.1)") if a[h] not in ("neutral", None) else None
    plan["source"].update(importer="katulu-authoring-v1", director_sha256=sha_json(director), import_report=report)
    return plan, report
