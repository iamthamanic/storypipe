"""Phase 1 manifest traversal collecting asset specs and pending rasters."""
from __future__ import annotations


def collect_manifest_specs(lib) -> tuple[list[tuple], list[tuple[int, object, str]]]:
    m = lib.manifest
    specs: list[tuple] = []
    raw_rasters: list[tuple[int, object, str]] = []

    def add(aid, rel, kind, description, **meta):
        idx = len(specs)
        if "raster" not in meta and str(rel).lower().endswith(".png") and kind != "sfx":
            raw_rasters.append((idx, rel, "background_back" if kind == "background" else "prop"))
        specs.append((aid, rel, kind, description, meta))

    def add_raster(aid, rel, kind, description, spec, rkind, **meta):
        idx = len(specs)
        raw_rasters.append((idx, spec, rkind))
        meta["_raster_pending"] = True
        specs.append((aid, rel, kind, description, meta))

    for rig, r in m.get("rigs", {}).items():
        for angle, a in r["angles"].items():
            pre = f"character/{rig}/{angle}"
            common = {"rig": rig, "species": r.get("species"), "anatomical_fangs": r.get("fang_count"), "angle": angle,
                      "viewBox": r.get("canvas", [0, 0, 300, 460]), "ground_anchor": r.get("ground"),
                      "status": r.get("status", "draft"), "source": r.get("source", m.get("default_source", "unspecified"))}
            add(pre + "/base", a["base"], "body", f"{rig} neutral body {angle}", layer=10, **common)
            for k, rel in a.get("eyes", {}).items():
                add(f"{pre}/eyes/{k}", rel, "expression", f"{rig} eyes '{k}' at {angle}", layer=20, emotion=k,
                    compatible_base=pre + "/base", **common)
            for k, rel in a.get("mouths", {}).items():
                add(f"{pre}/mouth/{k}", rel, "mouth", f"{rig} viseme {k} at {angle}", layer=30, viseme=k,
                    compatible_base=pre + "/base", **common)
            for mset, vs in (a.get("mouth_sets") or {}).items():  # (0.4.5) emotional mouth sets
                for k, rel in vs.items():
                    add(f"{pre}/mouthset/{mset}/{k}", rel, "mouth", f"{rig} viseme {k} ({mset} mouth set) at {angle}",
                        layer=30, viseme=k, mouth_set=mset, compatible_base=pre + "/base", **common)
            for layer in a.get("layers") or []:  # (0.9) painted PNG layer stack
                if layer.get("name") and layer.get("art"):
                    add(f"{pre}/layer/{layer['name']}", layer["art"], "part", f"{rig} layer {layer['name']} at {angle}",
                        layer=12, rig=rig, angle=angle, viewBox=r.get("canvas", [0, 0, 300, 460]),
                        status=r.get("status", "draft"), source=r.get("source", m.get("default_source", "unspecified")))
        for k, att in (r.get("attachments") or {}).items():  # (0.3) anchored attachment art (origin = hang point)
            if att.get("art"):
                add(f"character/{rig}/attachment/{k}", att["art"], "attachment", f"{rig} attachment '{k}'", layer=12, rig=rig,
                    viewBox=[-30, -30, 60, 60], status=att.get("status", r.get("status", "draft")),
                    source=att.get("source", r.get("source", m.get("default_source", "unspecified"))))
        for oname, o in (r.get("outfits") or {}).items():  # (0.4) wardrobe layers on the base rig
            for angle, vs in (o.get("views") or {}).items():
                arts = dict(vs.get("swap") or {})
                arts.update({l["name"]: l["art"] for l in vs.get("add") or []})
                for nm, rel in sorted(arts.items()):
                    if not rel:
                        continue
                    add(f"character/{rig}/outfit/{oname}/{angle}/{nm}", rel, "outfit", f"{rig} outfit '{oname}' layer {nm} at {angle}",
                        layer=11, rig=rig, angle=angle, outfit=oname, viewBox=r.get("canvas", [0, 0, 300, 460]),
                        status=o.get("status", r.get("status", "draft")), source=o.get("source", r.get("source", m.get("default_source", "unspecified"))))
                # (0.8.1 / SPX-21) pose/sit/bend variants scoped to the selected outfit
                for part, table in (vs.get("variants") or {}).items():
                    if not isinstance(table, dict):
                        continue
                    for variant, rel in table.items():
                        if not rel:
                            continue
                        add(f"character/{rig}/outfit/{oname}/{angle}/variant/{part}/{variant}", rel, "outfit_variant",
                            f"{rig} outfit '{oname}' {part}/{variant} at {angle}",
                            layer=11, rig=rig, angle=angle, outfit=oname, part=part, variant=variant,
                            viewBox=r.get("canvas", [0, 0, 300, 460]),
                            status=o.get("status", r.get("status", "draft")),
                            source=o.get("source", r.get("source", m.get("default_source", "unspecified"))))
        for view, table in (r.get("painted_parts") or {}).items():  # (0.9) painted PNG parts with pivot/parent
            if not isinstance(table, dict):
                continue
            for part, spec in table.items():
                if isinstance(spec, dict) and spec.get("art"):
                    add(f"character/{rig}/{view}/painted/{part}", spec["art"], "part",
                        f"{rig} painted part {part} at {view}", layer=10, rig=rig, angle=view,
                        viewBox=r.get("canvas", [0, 0, 300, 460]), status=r.get("status", "draft"),
                        source=r.get("source", m.get("default_source", "unspecified")))
        for part, variants in (r.get("parts") or {}).items():  # (0.4) drawing variants of a part (pose/cycle swaps)
            for variant, by_angle in variants.items():
                for angle, rel in (by_angle.items() if isinstance(by_angle, dict) else [("*", by_angle)]):
                    aid = f"character/{rig}/part/{part}/{variant}" if angle == "*" else f"character/{rig}/{angle}/part/{part}/{variant}"
                    add(aid, rel, "part", f"{rig} part {part} variant {variant}" + ("" if angle == "*" else f" at {angle}"), layer=10,
                        rig=rig, viewBox=r.get("canvas", [0, 0, 300, 460]), status=r.get("status", "draft"),
                        source=r.get("source", m.get("default_source", "unspecified")))
        for k, rel in (r.get("hands") or {}).items():  # (0.3) hand glyphs in hand-local coordinates
            add(f"character/{rig}/hand/{k}", rel, "hand", f"{rig} hand shape '{k}'", layer=15, rig=rig, hand_shape=k,
                viewBox=[-30, -30, 60, 60], status=r.get("status", "draft"), source=r.get("source", m.get("default_source", "unspecified")))
    for pid, pr in m.get("props", {}).items():
        for view, v in pr["views"].items():
            if v.get("raster"):  # (0.8) typed raster prop: RGBA PNG or PNG sequence; viewBox = image px
                f0_rel = v["raster"][0] if isinstance(v["raster"], list) else v["raster"]
                extra = {**({"grips": v["grips"]} if v.get("grips") else {}),
                         **({"seat_surface": v["seat_surface"]} if v.get("seat_surface") else {}),
                         **({"hand_3d": v["hand_3d"]} if v.get("hand_3d") else {})}
                add_raster(f"prop/{pid}/{view}", f0_rel, "prop", pr.get("description", pid), v, "prop",
                           angle=view, pivot=v.get("anchor"), status=pr.get("status", "draft"),
                           source=pr.get("source", m.get("default_source", "unspecified")), **extra)
                continue
            extra = {**({"grips": v["grips"]} if v.get("grips") else {}),
                     **({"seat_surface": v["seat_surface"]} if v.get("seat_surface") else {})}
            add(f"prop/{pid}/{view}", v["path"], "prop", pr.get("description", pid), angle=view, viewBox=v["viewBox"],
                pivot=v.get("anchor"), status=pr.get("status", "draft"), source=pr.get("source", m.get("default_source", "unspecified")),
                **extra)
    for bid, b in m.get("backgrounds", {}).items():
        for view, layers in b["views"].items():
            for layer, rel in layers.items():
                if isinstance(rel, dict) or str(rel).lower().endswith(".png"):  # (0.8) raster background / foreground layer
                    f0_src = rel["raster"] if isinstance(rel, dict) else rel
                    f0_rel = f0_src[0] if isinstance(f0_src, list) else f0_src
                    rkind = "background_back" if layer == "back" else "foreground"
                    add_raster(f"background/{bid}/{view}/{layer}", f0_rel, "background", f"{b.get('description', bid)} {view} {layer}",
                               rel, rkind, angle=view, layer_name=layer,
                               status=b.get("status", "draft"), source=b.get("source", m.get("default_source", "unspecified")),
                               **({"contacts": b["contacts"][view]} if (b.get("contacts") or {}).get(view) and layer == "back" else {}))
                    continue
                add(f"background/{bid}/{view}/{layer}", rel, "background", f"{b.get('description', bid)} {view} {layer}",
                    angle=view, layer_name=layer, viewBox=b.get("viewBox", [0, 0, 1080, 1920]),
                    status=b.get("status", "draft"), source=b.get("source", m.get("default_source", "unspecified")),
                    **({"contacts": b["contacts"][view]} if (b.get("contacts") or {}).get(view) and layer == "back" else {}))
    for fid, fx in m.get("effects", {}).items():
        add(f"effect/{fid}", fx["path"], "effect", fx.get("description", fid), viewBox=fx.get("viewBox", [0, 0, 1080, 1920]),
            status=fx.get("status", "draft"), source=fx.get("source", m.get("default_source", "unspecified")))
    for sid, sx in m.get("sfx", {}).items():  # (0.4) sound effects (48 kHz WAV) for the sfx event channel
        add(f"sfx/{sid}", sx["path"], "sfx", sx.get("description", sid), gain_db=float(sx.get("gain_db", -12.0)),
            license=sx.get("license"), status=sx.get("status", "draft"), source=sx.get("source", m.get("default_source", "unspecified")))
    for oid, o in m.get("overlays", {}).items():
        add(f"overlay/{oid}", o["path"], "overlay", o.get("description", oid), viewBox=o.get("viewBox", [0, 0, 1080, 1920]),
            qa_only=True, status=o.get("status", "draft"))
    return specs, raw_rasters
