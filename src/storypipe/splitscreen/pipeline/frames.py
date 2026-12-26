"""Caption formatting and splitscreen frame rendering."""
from __future__ import annotations

from ...timeline import frame_state
from ...util import sha_json
from ..captions import badge_style, layout_badge_caption
from ..compose import render_split_frame
from ..layout import load_layout, region_of, scale_layout
from ..timeline import frame_source_state
from ..video import prepare_frames
from .stages import region_project


def _caption_for(prod, st, layout_scaled):
    if not st.get("caption"):
        return None
    caps = prod.project.data["captions"]
    role = st["caption"].get("role") or ""
    if badge_style(prod.project):
        return layout_badge_caption(st["caption"], caps, layout_scaled, prod.scale, role, prod.project)
    from ...render import layout_caption
    box = prod.safe()["caption_box"]
    return layout_caption(st["caption"], caps, box, prod.scale)


def render_feature_frames(prod, frames: list[int]) -> tuple[dict, dict]:
    from ...compose import compose_svg, frame_camera
    tl, plan = prod.state["tl"], prod.state["plan"]
    layout = scale_layout(load_layout(prod.project), prod.scale)
    top0 = region_of(layout, "cartoon")
    canvas = (int(top0["canvas"][0]), int(top0["canvas"][1])) if top0.get("canvas") else (top0["w"], top0["h"])
    rproj = region_project(prod.project, layout, canvas)
    fps = tl["fps"]
    entry, src_frames = prepare_frames(prod.library, prod.state["splitscreen"]["edit"]["media"], prod.cache, fps)
    cams = prod.state.setdefault("cams", {})
    jobs, meta = {}, {}
    fcache = prod.cache / "frames"
    svg_memo = {}

    def svg_at(f):
        if f in svg_memo:
            return svg_memo[f]
        st = frame_state(tl, plan, f)
        if st.get("black"):
            svg_memo[f] = (None, st)
            return svg_memo[f]
        sh0 = plan["shots"][st["shot_index"]]
        sh, cam = frame_camera(sh0, st, rproj, prod.library, cams, tl=tl, plan=plan)
        posed = {}
        svg = compose_svg(sh, st, cam, rproj, prod.library, prod.state.setdefault("used_assets", set()), posed_out=posed)
        painted = {iid: info.get("painted") for iid, info in posed.items() if info.get("painted")}
        if painted:
            st = {**st, "painted": painted}
        svg_memo[f] = (svg, st, sh, cam)
        return svg_memo[f]

    for f in frames:
        packed = svg_at(f)
        st = packed[1]
        src = frame_source_state(tl, f)
        cap = None if st.get("black") else _caption_for(prod, st, layout)
        prev = None
        prev_svg = None
        if src.get("prev"):
            # outgoing cartoon: last non-black frame of previous content
            pf = max(0, f - 1)
            prev_svg = svg_at(pf)[0]
            prev = {"svg": prev_svg, "block": src["prev"]["block"], "t_in_block": src["prev"]["t_in_block"]}
        sh = packed[2] if len(packed) > 2 else None
        region_cam = None
        cartoon_fade = 0.0
        prev_cartoon = None
        if sh and not st.get("black"):
            from ...compose import effective_shot
            es = effective_shot(sh, st)
            rc = es.get("region_camera") or sh.get("region_camera")
            ts = tl["shots"][st["shot_index"]]
            if rc:
                from ..camera import lerp_camera
                span = max(1, ts["end_frame"] - ts["start_frame"] - 1)
                region_cam = lerp_camera(rc, st.get("shot_frame", 0) / span, canvas)
            # E8 cartoon crossfade at shot/cut start; duration does not change the timeline
            fade_ms = es.get("transition_ms")
            if fade_ms is None and (es.get("transition") == "crossfade" or sh.get("transition") == "crossfade"):
                fade_ms = (prod.project.data.get("source_edit") or {}).get("cartoon_crossfade_ms", 160)
            if fade_ms:
                nfade = max(1, int(round(int(fade_ms) * fps / 1000)))
                s0 = ts["start_frame"] if st.get("cut") is None else next(
                    c["start_frame"] for c in tl.get("cuts", []) if c["shot_id"] == sh["shot_id"] and c["index"] == st["cut"])
                if 0 <= f - s0 < nfade and f > 0:
                    cartoon_fade = (f - s0 + 1) / nfade
                    prev_cartoon = svg_at(f - 1)[0]
        overlays = []
        if st.get("overlays") and sh:
            from ..fx import actor_anchor
            from PIL import Image
            for ev in st["overlays"]:
                aid = ev["value"] if str(ev["value"]).startswith(("overlay/", "prop/")) else f"overlay/{ev['value']}"
                if not prod.library.has(aid):
                    aid = f"prop/{ev['value']}/front" if prod.library.has(f"prop/{ev['value']}/front") else aid
                if not prod.library.has(aid):
                    continue
                _e, pth = prod.library.resolve(aid)
                xy = actor_anchor(effective_shot(sh, st), st, ev.get("target") or sh["actors"][0]["instance_id"],
                                  ev.get("anchor") or "hip", canvas[0], canvas[1], prod.library)
                if xy:
                    overlays.append({"image": Image.open(pth), "xy": xy, "scale": 1.0})
        shimmer = None
        if st.get("shimmer"):
            ev = st["shimmer"][0]
            shimmer = min(1.0, max(0.0, (f - ev["start_frame"]) / max(1, ev["end_frame"] - ev["start_frame"])))
        key = sha_json({"split": True, "svg": None if packed[0] is None else __import__("hashlib").sha256(packed[0]).hexdigest(),
                        "src": [src["block"]["id"], round(src["t_in_block"], 4), round(src["fade"], 4)],
                        "cap": cap, "layout": layout, "media": entry["sha256"], "w": prod.W, "h": prod.H,
                        "cam": region_cam, "cf": round(cartoon_fade, 4), "sh": shimmer, "ov": len(overlays)})
        png = fcache / key[:2] / f"{key}.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        job = {"out": str(png), "svg": packed[0], "cap": cap, "layout": layout, "frames": src_frames,
               "block": src["block"], "t_in_block": src["t_in_block"], "fps": fps, "fade": src["fade"], "prev": prev,
               "canvas": canvas, "region_cam": region_cam, "cartoon_fade": cartoon_fade, "prev_cartoon_svg": prev_cartoon,
               "overlays": overlays, "shimmer": shimmer}
        if not png.is_file():
            render_split_frame(job)
        jobs[f] = (str(png), packed[0], cap, prod.W, prod.H)
        meta[f] = {"shot_id": st.get("shot_id"), "caption": st.get("caption") and " ".join(st["caption"]["words"]),
                   "caption_bbox": cap and cap.get("bbox"), "source_block": src["block"]["id"],
                   "source_t": round(src["block"]["source_in_s"] + src["t_in_block"], 4),
                   "layout": layout["id"], "frame_w": prod.W, "frame_h": prod.H, "black": bool(st.get("black"))}
    return jobs, meta
