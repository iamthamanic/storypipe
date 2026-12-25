"""Frame jobs, storyboard, render, mix, encode, verify, and deliver stages."""
from __future__ import annotations

from pathlib import Path


from ..compose import compose_svg, frame_camera, post_ops, screen_body_boxes, screen_head_boxes
from ..render import layout_caption, render_frames, renderer_identity
from ..review import storyboard
from ..timeline import frame_state
from ..util import save_json, sha_bytes, sha_file, sha_json


def _frame_png(cache: Path, key: str) -> Path:
    return cache / key[:2] / f"{key}.png"

def build_jobs(prod, frames: list[int]):
    tl, plan = prod.state["tl"], prod.state["plan"]
    fcache = prod.cache / "frames"
    rid = renderer_identity(prod.project)
    cams = prod.state.setdefault("cams", {})
    jobs, meta, used = {}, {}, prod.state.setdefault("used_assets", set())
    caps = prod.project.data["captions"]
    for f in frames:
        st = frame_state(tl, plan, f)
        if st["black"]:
            key = sha_json({"black": True, "w": prod.W, "h": prod.H, "r": rid})
            jobs[f] = (str(_frame_png(fcache, key)), None, None, prod.W, prod.H)
            meta[f] = {"black": True}
            continue
        sh0 = plan["shots"][st["shot_index"]]
        sh, cam = frame_camera(sh0, st, prod.project, prod.library, cams, tl=prod.state["tl"], plan=prod.state["plan"])
        posed, placed = {}, {}
        svg = compose_svg(sh, st, cam, prod.project, prod.library, used, posed_out=posed, props_out=placed)
        post = post_ops(cam, prod.project.fmt["width"], prod.project.fmt["height"])
        heads = screen_head_boxes(sh, cam, prod.library, prod.project.fmt["width"], prod.project.fmt["height"])
        choice = prod._caption_choice(st["caption"], sh0) if st["caption"] else None
        cap = layout_caption(st["caption"], caps, choice["box"], prod.scale) if st["caption"] else None
        if cap and choice.get("plate"):
            pl = choice["plate"]
            pad = float(pl.get("pad", 18))
            cap["plate"] = {**{k: pl[k] for k in ("color", "opacity", "radius") if k in pl},
                            "box": [round((cap["bbox"][0] - pad) * prod.scale, 1), round((cap["bbox"][1] - pad) * prod.scale, 1),
                                    round((cap["bbox"][2] + pad) * prod.scale, 1), round((cap["bbox"][3] + pad) * prod.scale, 1)]}
        key = sha_json({"svg": sha_bytes(svg), "cap": cap and {k: cap[k] for k in ("ops", "font", "stroke", "stroke_fill", "plate") if k in cap},
                        "post": post, "w": prod.W, "h": prod.H, "r": rid})
        png = _frame_png(fcache, key)
        png.parent.mkdir(parents=True, exist_ok=True)
        jobs[f] = (str(png), svg, cap, prod.W, prod.H, post)
        # (0.7) production landmarks from the pose matrices of this compose (no second compose): world px, plus their
        # projection through the frame's camera (tilt, warp) in output px
        from ..compose import actor_landmarks, planted_foot, to_screen
        DW, DH = prod.project.fmt["width"], prod.project.fmt["height"]
        landmarks, planted, shapes = {}, {}, {}
        for iid, info in posed.items():
            for name, v in actor_landmarks(info).items():
                landmarks[f"{iid}:{name}"] = v
            pf = planted_foot(info)
            if pf:
                planted[iid] = pf
            for hid, shape in ((info.get("res") or {}).get("hand_shapes") or {}).items():
                shapes[f"{iid}:{hid}"] = shape
        for pid, rec in placed.items():
            landmarks[f"prop:{pid}"] = rec["grip_world"]
            if rec.get("seat_world"):
                landmarks[f"prop:{pid}:seat"] = rec["seat_world"]
        scr = lambda x, y: [round(v * prod.scale, 2) for v in to_screen(cam, DW, DH, x, y)]
        landmarks_screen = {k: scr(v[0], v[1]) for k, v in landmarks.items()}
        props_meta = {pid: {**rec, "box_screen": [round(min(a, b), 1) for a, b in zip(
            scr(rec["box_world"][0], rec["box_world"][1]), scr(rec["box_world"][2], rec["box_world"][3]))] +
            [round(max(a, b), 1) for a, b in zip(scr(rec["box_world"][0], rec["box_world"][1]), scr(rec["box_world"][2], rec["box_world"][3]))]}
            for pid, rec in placed.items()}
        # prop placements + hand boxes for staging crop notes
        hands_xy = {}
        from ..compose import anchor_world as _aw
        for iid, info in posed.items():
            for name in (info.get("res") or {}).get("hands") or {}:
                aw = _aw(info, name)
                if aw is not None:
                    pad = 40.0 * float(info["A"][0])
                    sx0, sy0 = aw[0] * cam["zoom"] + cam["tx"], aw[1] * cam["zoom"] + cam["ty"]
                    hands_xy[f"{iid}:{name}"] = [sx0 - pad, sy0 - pad, sx0 + pad, sy0 + pad]
        # Part variants actually swapped this frame (bend/foreshorten / pose parts) — E-6 evidence.
        part_variants = {}
        joint_angles = {}
        for iid, info in posed.items():
            swapped = ((info.get("res") or {}).get("swapped") or {})
            if swapped:
                part_variants[iid] = dict(swapped)
            for jn, ch in (((info.get("res") or {}).get("joint_angles")) or {}).items():
                joint_angles[f"{iid}:{jn}"] = ch
        # caption_bbox: design-space (geometric_checks vs heads). caption_bbox_screen: output px
        # for delivery overlays (E-6/E-7 handoff — never omit when a caption was laid out).
        cap_bbox = cap["bbox"] if cap else None
        cap_bbox_screen = [round(v * prod.scale, 1) for v in cap_bbox] if cap_bbox else None
        meta[f] = {"shot_id": sh["shot_id"], "caption_bbox": cap_bbox, "caption_bbox_screen": cap_bbox_screen,
                   "heads": heads, "camera": cam,
                   "bodies": screen_body_boxes(sh, cam, prod.library, prod.project.fmt["width"], prod.project.fmt["height"],
                                               state=st, project=prod.project, posed=posed),
                   "hands": hands_xy, "landmarks": landmarks, "landmarks_screen": landmarks_screen,
                   "props": {pid: m_["box_screen"] for pid, m_ in props_meta.items()}, "prop_states": props_meta,
                   "hand_shapes": shapes, "part_variants": part_variants, "joint_angles": joint_angles,
                   **({"planted": planted} if planted else {}),
                   "frame_w": prod.W, "frame_h": prod.H,
                   "design_w": int(prod.project.fmt["width"]), "design_h": int(prod.project.fmt["height"]),
                   "focus_ids": [sh["focus"]], "state": {k: st[k] for k in ("actors",)},
                   "caption": st["caption"] and " ".join(st["caption"]["words"]),
                   "cut_index": st.get("cut")}
        if choice:
            meta[f]["caption_box"] = choice["box"]
            meta[f]["caption_choice"] = {k: choice[k] for k in ("index", "scores", "plate_reason") if k in choice}
    return jobs, meta


def s_storyboard(prod):
    tl = prod.state["tl"]
    mids = [(s["start_frame"] + s["end_frame"] - 1) // 2 for s in tl["shots"]]
    with prod.tr.step("storyboard", "render_mid_frames", render_frames, params={"frames": mids}) as r:
        if prod.splitscreen:
            from ..splitscreen.pipeline import render_feature_frames
            jobs, meta = render_feature_frames(prod, mids)
            n = 0
        else:
            jobs, meta = prod._jobs(mids)
            n = render_frames(list(jobs.values()))
        r["reason"] = "cache_hit" if n == 0 else "cache_miss"
        r["result"] = {"rendered": n, "reused": len(jobs) - n}
    lines = {l["line_id"]: l["text"] for l in tl["lines"]}
    tiles = []
    for s, f, sh in zip(tl["shots"], mids, prod.state["plan"]["shots"]):
        tiles.append((Path(jobs[f][0]), f"{s['shot_id']} {sh['camera']} f{s['start_frame']}-{s['end_frame'] - 1}\n{lines[s['line_id']]}"))
    with prod.tr.step("storyboard", "contact_sheet", storyboard) as r:
        p = storyboard(tiles, prod.out("review/storyboard.png"), title=f"{prod.ep_id} storyboard (draft art, preview)")
        r["outputs"] = [p]
    prod.state["storyboard"] = p


def s_render(prod):
    tl = prod.state["tl"]
    all_jobs, all_meta = {}, {}
    for s in tl["shots"]:
        fr = list(range(s["start_frame"], s["end_frame"]))
        forced = s["shot_id"] in prod.force_shots or "render" in prod.force_stages
        with prod.tr.step("render", s["shot_id"], render_frames, params={"frames": [fr[0], fr[-1]], "width": prod.W, "forced": forced}) as r:
            if prod.splitscreen:
                from ..splitscreen.pipeline import render_feature_frames
                jobs, meta = render_feature_frames(prod, fr)
                n = len(fr)
                r["reason"], r["status"] = "ok", "ok"
                r["result"] = {"frames": len(fr), "unique_images": len(fr), "rendered": n, "reused": 0, "splitscreen": True}
                all_jobs.update(jobs)
                all_meta.update(meta)
                continue
            jobs, meta = prod._jobs(fr)
            uniq = {j[0]: j for j in jobs.values()}
            before = {p: sha_file(Path(p)) for p in uniq if forced and Path(p).is_file()}
            diverged = []
            n = render_frames(list(uniq.values()), force=forced, diverged=diverged)
            if forced:
                same = len(before) - len(diverged)  # (0.8) a differing re-render never overwrites the cached reference
                r["reason"], r["status"] = "forced", "ok"
                r["result"] = {"frames": len(fr), "unique_images": len(uniq), "rendered": n, "reused": 0,
                               "identical_to_cached": same, "previously_cached": len(before), "camera": prod.state["cams"].get(s["shot_id"])}
                if diverged:
                    r["result"]["diverged"] = [d["diverged"] for d in diverged][:20]
                    r["warnings"] = [f"forced re-render differs from cache for {len(diverged)} image(s) (non-deterministic renderer?); "
                                     "the cached reference is kept, the new bytes are under cache/frames_diverged/"]
            else:
                r["reason"] = "cache_hit" if n == 0 else "cache_miss"
                r["status"] = "cached" if n == 0 else "ok"
                r["result"] = {"frames": len(fr), "unique_images": len(uniq), "rendered": n, "reused": len(uniq) - n,
                               "camera": prod.state["cams"].get(s["shot_id"])}
        all_jobs.update(jobs)
        all_meta.update(meta)
    tail = list(range(tl["black_from_frame"], tl["total_frames"]))
    if tail:
        with prod.tr.step("render", "tail_black", render_frames, params={"frames": len(tail)}) as r:
            jobs, meta = prod._jobs(tail)
            n = render_frames(list({j[0]: j for j in jobs.values()}.values()))
            r["reason"] = "cache_hit" if n == 0 else "cache_miss"
        all_jobs.update(jobs)
        all_meta.update(meta)
    frames = [Path(all_jobs[f][0]) for f in range(tl["total_frames"])]
    lst = prod.out("frames.json")
    save_json(lst, {"frames": [str(p.relative_to(prod.cache)) for p in frames], "width": prod.W, "height": prod.H,
                    "animation_fps": tl.get("fps"), "delivery_fps": prod.project.fmt.get("delivery_fps"),
                    "cache_root": "project_cache"})
    prod.state["frames"] = frames
    prod.state["frame_meta"] = all_meta
    # Persist frame geometry for animqa / transferred packages (deterministic reconstruct if missing later)
    meta_out = {str(f): {k: v for k, v in m.items() if k != "state"} for f, m in all_meta.items()}
    save_json(prod.out("review/frame_meta.json"), {"schema_version": "1.1", "width": prod.W, "height": prod.H,
                                                   "coordinates": __import__('storypipe.produce.runner', fromlist=['FRAME_META_COORDS']).FRAME_META_COORDS,
                                                   "animation_fps": tl.get("fps"),
                                                   "delivery_fps": prod.project.fmt.get("delivery_fps"),
                                                   "frames": meta_out})


