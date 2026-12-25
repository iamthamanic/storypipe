"""Event visibility, SFX audibility, and caption placement QA helpers (extracted from produce.py)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from ..audio import read_mono
from ..compose import compose_svg, frame_camera, post_ops, screen_head_boxes
from ..render import busyness
from ..timeline import frame_state
from ..util import sha_bytes, sha_json

VISIBILITY_VERSION = "vis-0.8"  # bump when the visibility / on-target method changes (invalidates the QA cache)


def measure_event_visibility(prod, threshold: float = 0.004, actor_threshold: float = 0.005) -> dict:
    """(0.3) For every visual event (and line-level pose) compare the composed frame with and without it at up to three
    sample frames inside its window (low-res raster, no captions). visible = changed-pixel ratio above threshold."""
    import io
    import cairosvg
    import numpy as np
    from PIL import Image
    import time
    from ..compose import screen_body_boxes, screen_head_boxes
    from ..coverage import ON_TARGET_MIN, VISUAL_CHANNELS, exclusive_on_target_share, figure_on_target_share, figure_states
    ACTOR_CHANNELS = {"expression", "look", "clip", "hand", "pose", "body", "view"}
    tl, plan = prod.state["tl"], prod.state["plan"]
    W, H = prod.project.fmt["width"], prod.project.fmt["height"]
    cams = prod.state.setdefault("cams", {})

    last = {}
    mask_cost = {"rasters": 0, "seconds": 0.0, "fallbacks": 0}

    def raster(sh, st):
        es, cam = frame_camera(sh, st, prod.project, prod.library, cams, tl=prod.state["tl"], plan=prod.state["plan"])
        posed, layers = {}, {}
        svg = compose_svg(es, st, cam, prod.project, prod.library, None, posed_out=posed, layers_out=layers)
        png = cairosvg.svg2png(bytestring=svg, output_width=216, output_height=384)
        last.update(es=es, cam=cam, posed=posed, state=st, layers=layers)
        return np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.int16)

    def boxes_of(f_):
        return screen_body_boxes(f_["es"], f_["cam"], prod.library, W, H, state=f_["state"], project=prod.project, posed=f_["posed"])

    def on_target_share(d, target, f1, f0):
        """(0.5.1) share of the changed pixels on the target's own visible figure in either compared state (alpha of the
        figure cut from the composed frames, see coverage.figure_on_target_share). Falls back to the posed-box exclusive
        share only if a figure cannot be rendered."""
        t0_ = time.perf_counter()
        try:
            states, n = figure_states(target, (f1, f0), boxes_of, W, H)
            mask_cost["rasters"] += n
            return figure_on_target_share(d, states), "figure_alpha"
        except Exception as ex:  # noqa: BLE001 - recorded; the fallback is still a geometric check, never a PASS by default
            mask_cost["fallbacks"] += 1
            prod.tr.emit(kind="warning", code="COVERAGE_MASK_FALLBACK", message=f"{target}: {ex}")
            return exclusive_on_target_share(d, boxes_of(f1), target, W, H), "posed_box_exclusive"
        finally:
            mask_cost["seconds"] += time.perf_counter() - t0_

    def actor_ratio(sh, st, sh0, st0, target):
        """(0.4.4) actor-level events: pixels changed anywhere in the frame (half resolution) relative to the target's
        on-screen head-box area. Only this event differs between the two renders, so every changed pixel is its effect;
        the head area is the size reference, so a small eye or thumb change of a small figure still counts and a moving
        figure (walk) is not missed by a static crop."""
        k = 0.5
        res = []
        for s_, t_ in ((sh, st), (sh0, st0)):
            es, cam = frame_camera(s_, t_, prod.project, prod.library, cams, tl=prod.state["tl"], plan=prod.state["plan"])
            svg = compose_svg(es, t_, cam, prod.project, prod.library, None)
            png = cairosvg.svg2png(bytestring=svg, output_width=int(W * k), output_height=int(H * k))
            res.append((np.asarray(Image.open(io.BytesIO(png)).convert("L"), dtype=np.int16), es, cam))
        box = screen_head_boxes(res[0][1], res[0][2], prod.library, W, H).get(target)
        if not box:
            return 0.0
        area = max(1.0, (box[2] - box[0]) * (box[3] - box[1]) * k * k)
        return float(np.sum(np.abs(res[0][0] - res[1][0]) > 12)) / area

    def actor_of(e):
        if e["channel"] == "prop":
            v = str(e.get("value", ""))
            return v.split(":")[1] if v.startswith("hold:") and v.count(":") >= 2 else None
        return e.get("target") if e["channel"] in ACTOR_CHANNELS else None

    shots = {s["shot_id"]: s for s in plan["shots"]}
    tshots = {s["shot_id"]: s for s in tl["shots"]}
    out = {}
    jobs = []
    for e in tl.get("events", []):
        if e["channel"] in VISUAL_CHANNELS and e.get("index") is not None:
            jobs.append((e["shot_id"], e["index"], e))
    for s in plan["shots"]:
        if s.get("line_action"):
            ts = tshots[s["shot_id"]]
            jobs.append((s["shot_id"], -1, {"start_frame": ts["start_frame"], "end_frame": ts["end_frame"], "channel": "pose"}))
    from ..coverage import CUT_INDEX_BASE
    tcuts = tl.get("cuts", [])
    for c in tcuts:  # (0.4) cuts: frame with the cut's set-up vs. the shot's own camera
        nxt = [x["start_frame"] for x in tcuts if x["shot_id"] == c["shot_id"] and x["start_frame"] > c["start_frame"]]
        end = min(nxt + [tshots[c["shot_id"]]["end_frame"]])
        jobs.append((c["shot_id"], CUT_INDEX_BASE + c["index"], {"start_frame": c["start_frame"], "end_frame": end, "channel": "cut",
                                                                 "value": c["camera"]}))
    qcache = prod.cache / "qa" / "visibility"
    qstat = {"hits": 0, "misses": 0, "corrupt": 0}
    from importlib import metadata as _md

    def svg_sha(sh_, st_):
        es, cam = frame_camera(sh_, st_, prod.project, prod.library, cams, tl=prod.state["tl"], plan=prod.state["plan"])
        return sha_bytes(compose_svg(es, st_, cam, prod.project, prod.library, None))
    for sid, idx, e in jobs:
        sh = shots[sid]
        a, b = e["start_frame"], max(e["start_frame"] + 1, e["end_frame"])
        frames = sorted({a, (a + b - 1) // 2, max(a, b - 2)})
        best = {"visible": False, "changed_ratio": 0.0, "frame": None}
        samples = []
        for f in frames:
            st = frame_state(tl, plan, f)
            if st.get("black"):
                continue
            if idx >= CUT_INDEX_BASE:
                tl0 = dict(tl, cuts=[x for x in tcuts if not (x["shot_id"] == sid and x["index"] == idx - CUT_INDEX_BASE)])
                sh0 = sh
            elif idx >= 0:
                tl0 = dict(tl, events=[x for x in tl["events"] if not (x["shot_id"] == sid and x.get("index") == idx)])
                sh0 = sh
            else:  # line-level pose: counterfactual = speaker in the rest pose
                tl0 = tl
                sh0 = dict(sh, actors=[dict(x, pose="neutral") if x["instance_id"] == sh["speaker"] else x for x in sh["actors"]])
            st0 = frame_state(tl0, plan, f) if idx >= 0 else frame_state(tl, dict(plan, shots=[sh0 if s_["shot_id"] == sid else s_ for s_ in plan["shots"]]), f)
            samples.append((f, st, sh0, st0))
        # (0.8) QA cache: the result is a pure function of the SVGs it rasterises (actual + counterfactual per sample frame),
        # the method version, thresholds and renderer; composing is cheap, rasterising is the cost
        qkey = sha_json({"v": VISIBILITY_VERSION, "thr": [threshold, actor_threshold, ON_TARGET_MIN], "cairosvg": _md.version("cairosvg"),
                         "channel": e["channel"], "target": actor_of(e) if 0 <= idx < CUT_INDEX_BASE else None,
                         "samples": [[f, svg_sha(sh, st), svg_sha(sh0, st0)] for f, st, sh0, st0 in samples]})
        qf = qcache / qkey[:2] / f"{qkey}.json"
        if qf.is_file():
            try:
                cached = json.loads(qf.read_text())
                if cached.get("key") != qkey:
                    raise ValueError("key mismatch")
                out[(sid, idx)] = cached["result"]
                qstat["hits"] += 1
                continue
            except (ValueError, KeyError, OSError) as ex:
                qstat["corrupt"] += 1
                prod.tr.emit(kind="warning", code="QA_CACHE_CORRUPT", message=f"{qf.name}: {ex}; recomputed")
        qstat["misses"] += 1
        for f, st, sh0, st0 in samples:
            img1 = raster(sh, st)
            f1 = dict(last)
            d = np.abs(img1 - raster(sh0, st0))
            f0 = dict(last)
            ratio = float(np.mean(d > 12))
            tgt = actor_of(e) if 0 <= idx < CUT_INDEX_BASE else None
            if ratio > best["changed_ratio"]:
                best = {**best, "visible": best["visible"] or ratio > threshold, "changed_ratio": round(ratio, 5), "frame": f}
                if tgt and e["channel"] != "prop":
                    sh_, method = on_target_share(d, tgt, f1, f0)
                    best["on_target_method"] = method
                    if sh_ is not None:
                        best["on_target_share"] = round(sh_, 3)
                        best["on_target"] = sh_ >= ON_TARGET_MIN
                    else:
                        # missing geometry / no assignable change → never invent a correct_target PASS
                        best["on_target"] = False
                        best["on_target_share"] = None
            if tgt and not best["visible"]:
                hr = actor_ratio(sh, st, sh0, st0, tgt)
                if hr >= best.get("actor_changed_ratio", 0.0):
                    best["actor_changed_ratio"] = round(hr, 5)
                    if hr > actor_threshold:
                        best["visible"] = True
                        best["frame"] = f
        best["channel"] = e["channel"]
        best["value"] = e.get("value")
        out[(sid, idx)] = best
        qf.parent.mkdir(parents=True, exist_ok=True)
        tmp = qf.with_suffix(f".tmp{os.getpid()}")
        tmp.write_text(json.dumps({"key": qkey, "result": best}))
        tmp.replace(qf)  # atomic: a reader never sees a half-written entry
    prod.tr.emit(kind="metric", code="QA_VISIBILITY_CACHE", **qstat)
    prod.state["qa_visibility_cache"] = qstat
    prod.tr.emit(kind="metric", code="COVERAGE_FIGURE_MASKS", rasters=mask_cost["rasters"],
                 seconds=round(mask_cost["seconds"], 3), fallbacks=mask_cost["fallbacks"])
    prod.state["coverage_mask_cost"] = {**mask_cost, "seconds": round(mask_cost["seconds"], 3)}
    out.update(prod._event_audibility())
    return out


def measure_event_audibility(prod, min_dbfs: float = -40.0, min_snr_db: float = -10.0) -> dict:
    """(0.4) sfx events: the effect's own contribution (library WAV x gain at its start frame, before loudnorm) must reach
    min_dbfs peak and must not be buried under dialogue (RMS ratio vs. the dialogue in the same window >= min_snr_db)."""
    import numpy as np
    tl = prod.state["tl"]
    out = {}
    evs = [e for e in tl.get("events", []) if e["channel"] == "sfx" and e.get("index") is not None]
    if not evs:
        return out
    dia = np.zeros(tl["total_samples"], dtype=np.float32)
    for ln in tl["lines"]:
        a, _ = read_mono(Path(prod.state["utts"][ln["line_id"]]["wav"]))
        s0 = ln["start_sample"]
        dia[s0:s0 + len(a)] += a[: max(0, len(dia) - s0)]
    for e in evs:
        ent, pth = prod.library.resolve(e["value"])
        a, _ = read_mono(pth)
        g = (10 ** (float(ent.get("gain_db", -12.0)) / 20.0)) * float(e.get("intensity", 1.0))
        x = g * a
        s0 = e["start_frame"] * tl["samples_per_frame"]
        d = dia[s0:s0 + len(x)]
        pk = float(np.max(np.abs(x))) if len(x) else 0.0
        peak = 20 * np.log10(max(1e-9, pk))
        act = np.abs(x) >= 0.1 * pk  # the effect's active part (ignores its silent tail)
        act = act[: len(d)]
        # masking-aware: compare power only in the frequency bands the effect occupies (its spectrum vs. the dialogue's)
        if act.any():
            idx = np.nonzero(act)[0]
            xs, ds = x[idx[0]: idx[-1] + 1], d[idx[0]: idx[-1] + 1]
            X, D = np.abs(np.fft.rfft(xs)) ** 2, np.abs(np.fft.rfft(ds, n=len(xs))) ** 2
            band = X >= 0.01 * X.max()
            px, pd = float(X[band].sum()), float(D[band].sum())
        else:
            px = pd = 0.0
        snr = 99.0 if pd < 1e-12 else 10 * np.log10(max(1e-12, px) / pd)
        ok = peak >= min_dbfs and snr >= min_snr_db
        out[(e["shot_id"], e["index"])] = {"visible": bool(ok), "check": "audibility", "peak_dbfs": round(peak, 1),
                                           "snr_vs_dialogue_db": round(snr, 1), "changed_ratio": None, "frame": e["start_frame"],
                                           "channel": "sfx", "value": e["value"]}
    return out


def choose_caption_box(prod, cap_state: dict, sh: dict) -> dict:
    """(0.3) caption box + backing plate, decided once per caption chunk on the chunk's first frame (so storyboard,
    preview and full render agree). Candidates come from the project (safe_area.caption_boxes); default = caption_box."""
    memo = prod.state.setdefault("caption_choice", {})
    ck = f"{sh['shot_id']}:{cap_state['start_frame']}"
    if ck in memo:
        return memo[ck]
    safe = prod.safe()
    caps = prod.project.data["captions"]
    place = caps.get("placement") or {}
    plate = {"mode": "auto", "threshold": 0.16, "color": "#000000", "opacity": 0.55, "radius": 26, "pad": 18, **(caps.get("plate") or {})}
    cands = [list(b) for b in (place.get("candidates") or safe.get("caption_boxes") or [safe["caption_box"]])]
    W, H = prod.project.fmt["width"], prod.project.fmt["height"]
    res = {"box": cands[0], "index": 0}
    if place.get("mode", "auto") == "fixed" and plate["mode"] == "never":
        memo[ck] = res
        return res
    tl, plan = prod.state["tl"], prod.state["plan"]
    st0 = frame_state(tl, plan, cap_state["start_frame"])
    cams = prod.state.setdefault("cams", {})
    sh, cam = frame_camera(sh, st0, prod.project, prod.library, cams, tl=prod.state["tl"], plan=prod.state["plan"])
    svg0 = compose_svg(sh, st0, cam, prod.project, prod.library, None)
    heads = list(screen_head_boxes(sh, cam, prod.library, W, H).values())
    sc = busyness(svg0, post_ops(cam, W, H), cands if place.get("mode", "auto") != "fixed" else cands[:1], W, H, heads,
                  ink_light=caps.get("ink", "light") == "light")
    idx = 0
    margin = float(place.get("prefer_margin", 0.12))
    for i, s in enumerate(sc[1:], 1):
        if s["score"] < sc[idx]["score"] - margin:
            idx = i
    res = {"box": sc[idx]["box"], "index": idx, "scores": sc}
    chosen = sc[idx]
    if plate["mode"] == "always" or (plate["mode"] == "auto" and (chosen["busy"] > plate["threshold"] or chosen["lum"] > 0.6)):
        res["plate"] = plate
        res["plate_reason"] = "always" if plate["mode"] == "always" else f"busy {chosen['busy']} lum {chosen['lum']}"
    memo[ck] = res
    return res
