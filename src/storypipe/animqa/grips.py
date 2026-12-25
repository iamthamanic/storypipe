"""Grip checks, prop-body contact checks, foot slide, prop-over-face, and side-by-side renders."""
from __future__ import annotations

from pathlib import Path

from ..util import load_json, save_json
from .frames import ANIMQA_SCHEMA, _frame_index

_SIDE_ALIASES = {
    "hand_r": {"hand_r", "right_hand", "r_hand"},
    "right_hand": {"hand_r", "right_hand", "r_hand"},
    "r_hand": {"hand_r", "right_hand", "r_hand"},
    "hand_l": {"hand_l", "left_hand", "l_hand"},
    "left_hand": {"hand_l", "left_hand", "l_hand"},
    "l_hand": {"hand_l", "left_hand", "l_hand"},
}


def _shape_matches_grip(shape: str, allowed: list) -> bool:
    """True if glyph name matches a grip rule entry (strip _front/_back; contact≈closed)."""
    allowed_set = set(allowed)
    if shape in allowed_set:
        return True
    stem = shape.rsplit("_", 1)[0] if shape.endswith(("_front", "_back")) else shape
    if stem in allowed_set:
        return True
    bits = stem.split("_")
    if len(bits) >= 3 and bits[0] == "grip":
        phase = {"contact": "closed", "approach": "open", "preshape": "open"}.get(bits[2], bits[2])
        return f"grip_{bits[1]}_{phase}" in allowed_set
    return False


def _side_matches_grip(anchor: str | None, sides: list) -> bool:
    if not anchor:
        return False
    if anchor in sides:
        return True
    aliases = _SIDE_ALIASES.get(anchor, {anchor})
    return bool(aliases & set(sides))


def grip_checks(frame_meta: dict) -> dict:
    """Per held frame: the hand shape shown, the hand side and the prop rotation against the grip's rules
    (type, hand_shapes, sides, rot_range). Tweening frames are approach frames, not grips. No grip rules -> not_evaluated.
    (0.8.1 / SPX-05/06) also measures hand↔prop grip distance in world px on every held frame (parent-transfer residual)."""
    phases = {}
    for f in sorted(frame_meta, key=lambda k: int(k)):
        m = frame_meta[f]
        lm = m.get("landmarks") or {}
        for pid, ps in (m.get("prop_states") or {}).items():
            if ps.get("mode") != "held" or ps.get("tween"):
                continue
            key = f"{pid}@{ps.get('actor')}:{ps.get('anchor')}:{ps.get('grip') or '-'}"
            ph = phases.setdefault(key, {"prop": pid, "actor": ps.get("actor"), "anchor": ps.get("anchor"), "grip": ps.get("grip"),
                                         "frames": [], "violations": [], "rules": ps.get("grip_rules"),
                                         "lock_distances": [], "max_lock_px": 0.0})
            ph["frames"].append(int(f))
            hand = lm.get(f"{ps.get('actor')}:{ps.get('anchor')}")
            prop = lm.get(f"prop:{pid}") or (ps.get("grip_world") and list(ps["grip_world"][:2]))
            if hand is None or prop is None:
                # Missing / untransformed grip anchor must not produce a Grip-Lock PASS.
                ph["violations"].append({"frame": int(f), "issues": ["grip anchor or prop grip landmark missing (no lock PASS)"]})
                ph.setdefault("unmeasured_frames", []).append(int(f))
            elif hand and prop:
                dist = ((hand[0] - prop[0]) ** 2 + (hand[1] - prop[1]) ** 2) ** 0.5
                ph["lock_distances"].append({"frame": int(f), "distance_px": round(dist, 3)})
                ph["max_lock_px"] = max(ph["max_lock_px"], dist)
            rules = ps.get("grip_rules")
            if not rules:
                continue
            shape = (m.get("hand_shapes") or {}).get(f"{ps.get('actor')}:{ps.get('anchor')}")
            bad = []
            if rules.get("hand_shapes"):
                # Required grips (0.7): unknown/missing shape fails; aliases via _shape_matches_grip (0.8.1).
                if shape is None:
                    bad.append("hand shape unknown in this frame")
                elif not _shape_matches_grip(shape, rules["hand_shapes"]):
                    bad.append(f"hand shape {shape} not in {rules['hand_shapes']}")
            if rules.get("sides") and not _side_matches_grip(ps.get("anchor"), rules["sides"]):
                bad.append(f"held by {ps.get('anchor')}, grip allows {rules['sides']}")
            rr = rules.get("rot_range")
            if rr and not (float(rr[0]) <= float(ps.get("rot_deg", 0)) <= float(rr[1])):
                bad.append(f"prop rotation {ps.get('rot_deg')} outside {rr}")
            if bad:
                ph["violations"].append({"frame": int(f), "issues": bad})
    items = []
    for key, ph in phases.items():
        lock_tol = float((ph.get("rules") or {}).get("lock_tolerance_px", 1.0))
        lock_fail = ph["max_lock_px"] > lock_tol and ph["lock_distances"]
        if lock_fail:
            ph["violations"].append({"frame": "hold", "issues": [f"grip lock max {ph['max_lock_px']:.3f}px > {lock_tol}px (SPX-05)"]})
        st = "not_evaluated" if not ph["rules"] and not ph["lock_distances"] else "fail" if ph["violations"] else "pass"
        items.append({"id": key, **{k: v for k, v in ph.items() if k not in ("frames", "lock_distances")},
                      "frames": [ph["frames"][0], ph["frames"][-1]],
                      "held_frames": len(ph["frames"]), "lock_samples": len(ph["lock_distances"]),
                      "status": st,
                      **({"reason": "prop grip has no rules (hand_shapes / sides / rot_range)"} if st == "not_evaluated" else {}),
                      "note": "a locked anchor alone is not evidence of a believable grip drawing (human review)"})
    return {"status": "evaluated" if any(i["status"] != "not_evaluated" for i in items) else "not_evaluated", "items": items}


def contact_checks(tl: dict, frame_meta: dict) -> dict:
    """Declared contact phases (channel contact): per frame the distance between the actor landmark and the target
    (prop grip, background contact point, ground line, other landmark) in world px against tolerance_px."""
    items = []
    for e in tl.get("events", []):
        if e.get("channel") != "contact":
            continue
        tol = float(e.get("tolerance_px", 12))
        bad, measured, unmeasured = [], 0, []
        for f in range(e["start_frame"], e["end_frame"]):
            lm = ((frame_meta.get(str(f)) or frame_meta.get(f) or {}).get("landmarks") or {})
            a = lm.get(e.get("contact_anchor"))
            tgt = e.get("contact_target", "")
            if tgt.endswith(":seat"):
                # Prefer per-frame seat_world from prop transform; fall back to landmark or static target_xy.
                pid = tgt.split(":")[1] if tgt.startswith("prop:") else None
                ps = ((frame_meta.get(str(f)) or frame_meta.get(f) or {}).get("prop_states") or {}).get(pid or "")
                b = (ps or {}).get("seat_world") or lm.get(tgt) or lm.get(f"prop:{pid}:seat")
                if b is None and e.get("seat_local") and ps and ps.get("grip_world") is not None:
                    from ..compose import prop_local_to_world
                    gl = ps.get("grip_local") or [0.0, 0.0]
                    gw = ps["grip_world"]
                    b = list(prop_local_to_world(e["seat_local"][0], e["seat_local"][1],
                                                 gw[0], gw[1], float(ps.get("scale", 1.0)),
                                                 float(ps.get("rot_deg", 0.0)), gl))
                if b is None:
                    b = e.get("target_xy")  # last resort (prop-local only — may fail under moved props)
            elif e.get("target_xy") and not (e.get("seat_local") and tgt.endswith(":seat")):
                b = e["target_xy"]
            elif tgt.endswith(":ground_line"):
                g = lm.get(tgt.replace(":ground_line", ":ground"))
                b = [a[0], g[1]] if (a and g) else None
            else:
                b = lm.get(tgt)
            if not a or not b:
                unmeasured.append(f)
                continue
            measured += 1
            dist = ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
            if dist > tol:
                bad.append({"frame": f, "distance_px": round(dist, 2)})
        st = "not_evaluated" if not measured else "fail" if bad else ("partial" if unmeasured else "pass")
        items.append({"id": f"{e['shot_id']}#{e.get('index')}", "kind": e.get("kind"), "anchor": e.get("contact_anchor"),
                      "target": e.get("contact_target"), "frames": [e["start_frame"], e["end_frame"] - 1], "tolerance_px": tol,
                      "measured_frames": measured, "unmeasured_frames": unmeasured[:20], "violations": bad[:20], "status": st})
    return {"status": "evaluated" if items else "not_evaluated", "items": items,
            "reason": None if items else "no contact events in the timeline"}


def foot_slide(frame_meta: dict, segments: list[dict], tolerance_px: float = 1.0) -> dict:
    """While one walk drawing plants a foot (frame_meta.planted), that foot's world point must stay put: drift per
    plant phase in world px. No plant data -> not_evaluated."""
    items = []
    for sg in segments:
        phase = {}
        for f in range(sg["start"], sg["end"] + 1):
            m = frame_meta.get(str(f)) or frame_meta.get(f) or {}
            for iid, foot in (m.get("planted") or {}).items():
                p = (m.get("landmarks") or {}).get(f"{iid}:{foot}")
                cur = phase.get(iid)
                if cur and cur["foot"] == foot and cur["last"] == f - 1 and p:
                    cur["pts"].append(p)
                    cur["last"] = f
                else:
                    if cur:
                        items.append(cur)
                    phase[iid] = {"actor": iid, "foot": foot, "first": f, "last": f, "pts": [p] if p else [], "segment": sg}
        items += list(phase.values())
    out = []
    for it in items:
        pts = it.pop("pts")
        if len(pts) < 2:
            continue
        drift = max(((x - pts[0][0]) ** 2 + (y - pts[0][1]) ** 2) ** 0.5 for x, y in pts)
        out.append({**it, "drift_px": round(drift, 3), "status": "fail" if drift > tolerance_px else "pass"})
    return {"status": "evaluated" if out else "not_evaluated", "tolerance_px": tolerance_px, "items": out,
            "reason": None if out else "no planted-foot data (rig cycles.walk.feet / plant)"}


def prop_over_face(frame_meta: dict, min_cover: float = 0.25) -> dict:
    """A prop box covering a large part of a head box (screen px) is reported, except when the prop is held by that
    actor in an insert (camera mode prop). Evidence for review; intentional occlusion is decided by a human."""
    hits = []
    for f, m in frame_meta.items():
        heads, insert = m.get("heads") or {}, ((m.get("camera") or {}).get("mode") == "prop")
        for pid, pb in (m.get("props") or {}).items():
            ps = (m.get("prop_states") or {}).get(pid) or {}
            for iid, hb in heads.items():
                ix = max(0.0, min(pb[2], hb[2]) - max(pb[0], hb[0]))
                iy = max(0.0, min(pb[3], hb[3]) - max(pb[1], hb[1]))
                cover = ix * iy / max(1e-6, (hb[2] - hb[0]) * (hb[3] - hb[1]))
                if cover >= min_cover and not (insert and ps.get("actor") == iid):
                    hits.append({"frame": int(f), "prop": pid, "actor": iid, "head_cover": round(cover, 3)})
    hits.sort(key=lambda h: h["frame"])
    return {"status": "evaluated" if frame_meta else "not_evaluated", "min_cover": min_cover, "items": hits[:50], "count": len(hits)}


# ====================================================================== (0.7) synchronised before / after comparison
def _line_map(la: dict, lb: dict):
    """sample offset in line A -> sample offset in line B, piecewise linear through the measured word boundaries of the same
    line (same tokens) in both runs; only start/end when the word lists differ (recorded)."""
    wa, wb = la.get("words") or [], lb.get("words") or []
    same = [w["text"] for w in wa] == [w["text"] for w in wb]
    pa = [la["start_sample"]] + ([x for w in wa for x in (w["start_sample"], w["end_sample"])] if same else []) + [la["end_sample"]]
    pb = [lb["start_sample"]] + ([x for w in wb for x in (w["start_sample"], w["end_sample"])] if same else []) + [lb["end_sample"]]

    def f(s):
        for i in range(len(pa) - 1):
            if pa[i] <= s <= pa[i + 1]:
                span = pa[i + 1] - pa[i]
                return pb[i] + (pb[i + 1] - pb[i]) * ((s - pa[i]) / span if span else 0.0)
        return pb[-1] + (s - pa[-1])  # after the last word (pause / hold): same rate
    return f, ("word_anchors" if same else "line_start_end_only (word lists differ)")


def side_by_side(run_a: Path, run_b: Path, out_dir: Path, per_shot: int = 6) -> dict:
    """Paired frames of two runs per shot, aligned on the shared time base through word anchors (not by frame index and never
    stretched): for each sampled frame of run A the frame of run B at the same word-relative time. Writes A | B | diff rows as
    one PNG sheet per shot + JSON (mapping, unequal lengths, unpaired frames). Both runs stay untouched."""
    import numpy as np
    from PIL import Image, ImageDraw
    run_a, run_b = Path(run_a), Path(run_b)
    ta, tb = load_json(run_a / "timeline.json"), load_json(run_b / "timeline.json")
    pa, pb = _frame_index(run_a), _frame_index(run_b)
    out_dir.mkdir(parents=True, exist_ok=True)
    shots = []
    for sa in ta["shots"]:
        sb = next((s for s in tb["shots"] if s["shot_id"] == sa["shot_id"]), None)
        row = {"shot_id": sa["shot_id"], "frames_a": sa["end_frame"] - sa["start_frame"],
               "frames_b": (sb["end_frame"] - sb["start_frame"]) if sb else None}
        if sb is None:
            shots.append({**row, "status": "unpaired", "reason": "shot missing in run B"})
            continue
        la = next(l for l in ta["lines"] if l["line_id"] == sa["line_id"])
        lb = next((l for l in tb["lines"] if l["line_id"] == sb["line_id"]), None)
        fmap, basis = _line_map(la, lb) if lb else (None, "none")
        n = row["frames_a"]
        picks = sorted({sa["start_frame"] + round(i * (n - 1) / max(1, per_shot - 1)) for i in range(per_shot)})
        pairs, tiles = [], []
        for fa in picks:
            ca = fa * ta["samples_per_frame"] + ta["samples_per_frame"] // 2
            fb = int(fmap(ca) // tb["samples_per_frame"]) if fmap else None
            ok = fb is not None and sb["start_frame"] <= fb < sb["end_frame"]
            pr = {"frame_a": fa, "frame_b": fb if ok else None, "basis": basis}
            if not ok:
                pr["status"] = "unpaired (outside run B shot)"
            elif not (pa.get(fa) and pb.get(fb) and Path(pa[fa]).is_file() and Path(pb[fb]).is_file()):
                pr["status"] = "missing frame file"
            else:
                A, B = Image.open(pa[fa]).convert("RGB"), Image.open(pb[fb]).convert("RGB")
                Bs = B if B.size == A.size else B.resize(A.size)
                d = np.abs(np.asarray(A, dtype=np.int16) - np.asarray(Bs, dtype=np.int16)).max(axis=2)
                pr.update(status="paired", changed_px=int((d > 0).sum()), resized_b=B.size != A.size)
                tiles.append((fa, fb, A, Bs, Image.fromarray(np.clip(d * 3, 0, 255).astype("uint8")).convert("RGB")))
            pairs.append(pr)
        if tiles:
            w = 200
            h = int(tiles[0][2].height * w / tiles[0][2].width)
            sheet = Image.new("RGB", (3 * w + 8, len(tiles) * (h + 18)), "white")
            dr = ImageDraw.Draw(sheet)
            for i, (fa, fb, A, Bs, D) in enumerate(tiles):
                y = i * (h + 18)
                dr.text((2, y + 2), f"A f{fa} | B f{fb} | diff", fill="black")
                for k, im in enumerate((A, Bs, D)):
                    sheet.paste(im.resize((w, h)), (k * (w + 4), y + 16))
            dest = out_dir / f"sbs_{sa['shot_id']}.png"
            sheet.save(dest)
            row["sheet"] = str(dest)
        row.update(status="compared", basis=basis, pairs=pairs,
                   length_note=None if row["frames_a"] == row["frames_b"] else
                   f"unequal lengths ({row['frames_a']} vs {row['frames_b']} frames): paired by word-relative time, not stretched")
        shots.append(row)
    rep = {"schema_version": ANIMQA_SCHEMA, "run_a": str(run_a), "run_b": str(run_b), "shots": shots,
           "time_base": {"a": [ta["sample_rate"], ta["fps"]], "b": [tb["sample_rate"], tb["fps"]]},
           "only_in_b": [s["shot_id"] for s in tb["shots"] if s["shot_id"] not in {x["shot_id"] for x in ta["shots"]}]}
    save_json(out_dir / "side_by_side.json", rep)
    return rep
