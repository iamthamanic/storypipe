"""Required asset-ID collection from resolved plans."""
from __future__ import annotations

from .. import rigmotion as rm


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
