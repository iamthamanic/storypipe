"""Motion spacing, contact phases, staging visibility, and run regression diffs."""
from __future__ import annotations

from pathlib import Path

from ..review import geometric_checks
from ..util import load_json
from .frames import ANIMQA_SCHEMA


def _normalize_landmarks(landmarks: dict | None) -> dict[int, dict]:
    """Accept {frame: {name: [x,y]}} with int or str frame keys; return int-keyed dict used for all indexing."""
    if not landmarks:
        return {}
    out = {}
    for k, v in landmarks.items():
        out[int(k)] = v
    return out


def motion_spacing(tl: dict, landmarks: dict | None = None) -> dict:
    """5.3 Motion/spacing from optional landmarks {frame: {name: [x,y]}}. Missing → not_evaluated.

    After int-converting landmark keys, all indexing uses the normalized int-key dict (no KeyError on JSON string keys).
    """
    lm = _normalize_landmarks(landmarks)
    if not lm:
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no landmark / anchor positions provided (do not invent joint positions)",
                "paths": [], "jumps": [], "spacing": [], "velocity": [], "acceleration": []}
    names = sorted({n for fr in lm.values() for n in fr})
    paths, jumps, spacing, velocity, acceleration = [], [], [], [], []
    frames = sorted(lm)
    for name in names:
        pts = [(f, lm[f][name]) for f in frames if name in lm[f]]
        paths.append({"name": name, "samples": [{"frame": f, "xy": xy} for f, xy in pts]})
        dists = []
        for i in range(1, len(pts)):
            f0, (x0, y0) = pts[i - 1]
            f1, (x1, y1) = pts[i]
            dist = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            dt = max(1, f1 - f0)
            vel = dist / dt
            dists.append(dist)
            spacing.append({"name": name, "from": f0, "to": f1, "distance": round(dist, 3)})
            velocity.append({"name": name, "from": f0, "to": f1, "velocity_px_per_frame": round(vel, 3)})
            if f1 == f0 + 1 and dist > 80:
                jumps.append({"name": name, "frame": f1, "distance": round(dist, 3),
                              "severity": "warn",
                              "note": "large inter-frame jump — check cut/smear/swap/drawing change before treating as error"})
        for i in range(1, len(velocity)):
            if velocity[i]["name"] != name or velocity[i - 1]["name"] != name:
                continue
            acceleration.append({"name": name, "at": velocity[i]["to"],
                                 "accel": round(velocity[i]["velocity_px_per_frame"] - velocity[i - 1]["velocity_px_per_frame"], 3)})
        # weight / contour spacing note: uneven spacing flagged when coefficient of variation is high
        if len(dists) >= 3:
            import statistics
            mean = statistics.mean(dists) or 1.0
            cv = statistics.pstdev(dists) / mean
            spacing.append({"name": name, "spacing_cv": round(cv, 3),
                            "note": "high CV suggests uneven weight spacing — review ease, not auto-fail"})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated", "paths": paths, "spacing": spacing,
            "velocity": velocity, "acceleration": acceleration, "jumps": jumps}


def contact_phases_from_holds(tl: dict, landmarks: dict | None = None) -> dict | None:
    """Derive contact phase specs from prop hold events when landmarks for hand+prop exist."""
    lm = _normalize_landmarks(landmarks)
    if not lm:
        return None
    phases = {}
    for e in tl.get("events") or []:
        if e.get("channel") != "prop":
            continue
        val = str(e.get("value") or "")
        if not val.startswith("hold:") or val.count(":") < 2:
            continue
        _, actor, anchor = val.split(":", 2)
        pid = e.get("target") or "prop"
        hand_key = f"{actor}:{anchor}"
        prop_key = f"prop:{pid}"
        samples = []
        for f in range(e["start_frame"], e.get("end_frame", e["start_frame"] + 1)):
            fr = lm.get(f) or {}
            if hand_key in fr and prop_key in fr:
                samples.append({"frame": f, "a": fr[hand_key][:2], "b": fr[prop_key][:2]})
        if samples:
            phases[f"hold_{pid}_{e.get('index', 0)}"] = {
                "anchors": {"a": hand_key, "b": prop_key}, "max_sep_px": 48, "samples": samples,
                "derived_from": "prop_hold_event"}
    return phases or None


def contact_points(tl: dict, contacts: dict | None = None) -> dict:
    """5.4 Contact review. contacts = {phase_id: {frames, anchors: {a,b}, max_sep_px}}."""
    if not contacts:
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no contact phases / anchor coordinates supplied", "items": []}
    items = []
    for pid, spec in contacts.items():
        a_name, b_name = (spec.get("anchors") or {}).get("a"), (spec.get("anchors") or {}).get("b")
        samples = spec.get("samples") or []
        if not a_name or not b_name or not samples:
            items.append({"id": pid, "status": "not_evaluated", "reason": "incomplete contact metadata"})
            continue
        bad = []
        max_sep = float(spec.get("max_sep_px", 12))
        for s in samples:
            ax, ay = s["a"]
            bx, by = s["b"]
            d = ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
            if d > max_sep:
                bad.append({"frame": s["frame"], "sep_px": round(d, 2)})
        items.append({"id": pid, "status": "fail" if bad else "pass", "violations": bad[:20],
                      "anchors": {"a": a_name, "b": b_name}, "max_sep_px": max_sep,
                      "derived_from": spec.get("derived_from")})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated", "items": items}


def table_hip_sit_foot(tl: dict, landmarks: dict | None = None, frame_meta: dict | None = None) -> dict:
    """Measure table/hip/sit/foot only when data exists; else not_evaluated. No invented joints."""
    lm = _normalize_landmarks(landmarks)
    keys_wanted = ("hip", "sit", "foot", "table", "ground")
    present = sorted({n for fr in lm.values() for n in fr if any(k in n.lower() for k in keys_wanted)})
    if not present and not any((m.get("landmarks") or {}) for m in (frame_meta or {}).values()):
        return {"schema_version": ANIMQA_SCHEMA, "status": "not_evaluated",
                "reason": "no hip/sit/foot/table landmarks in supplied data", "items": []}
    items = []
    for name in present:
        pts = [(f, lm[f][name]) for f in sorted(lm) if name in lm[f]]
        items.append({"name": name, "samples": len(pts), "status": "evaluated" if pts else "not_evaluated"})
    return {"schema_version": ANIMQA_SCHEMA, "status": "evaluated" if items else "not_evaluated", "items": items}


def staging_visibility(frame_meta: dict, safe: dict, cameras=None, tl=None, plan=None,
                       frame_w: int | None = None, frame_h: int | None = None) -> dict:
    """5.5 Visibility/staging — reuses geometric_checks; crop notes use actual resolution."""
    tl = tl or {"captions": [], "lines": [], "samples_per_frame": 1, "sample_rate": 1, "total_frames": 0, "black_from_frame": 0}
    plan = plan or {}
    if not frame_meta:
        return {"schema_version": ANIMQA_SCHEMA, "geometric": [], "crops": [],
                "status": "not_evaluated",
                "reason": "missing frame_meta — refuse geometric PASS",
                "note": "intentional close-ups may crop; engine does not auto-approve staging"}
    # infer resolution from meta when not provided
    if not frame_w or not frame_h:
        for m in frame_meta.values():
            frame_w = frame_w or m.get("frame_w")
            frame_h = frame_h or m.get("frame_h")
            if frame_w and frame_h:
                break
    geo = geometric_checks(tl, plan, frame_meta, safe, cameras=cameras, frame_w=frame_w, frame_h=frame_h)
    extra = []
    for f, m in frame_meta.items():
        fw = int(m.get("frame_w") or frame_w or 0)
        fh = int(m.get("frame_h") or frame_h or 0)
        if not fw or not fh:
            continue
        for key, label in (("hands", "hand"), ("props", "prop"), ("bodies", "body")):
            for iid, box in (m.get(key) or {}).items():
                if box[0] > fw or box[2] < 0 or box[1] > fh or box[3] < 0:
                    extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "fully_outside_frame"})
                elif box[0] < 0 or box[2] > fw or box[1] < 0 or box[3] > fh:
                    allow = (cameras or {}).get((m.get("camera") or {}).get("preset"), {}).get("allow_head_crop", False)
                    if not allow and key in ("hands", "props"):
                        extra.append({"frame": f, "id": f"{label}:{iid}", "issue": "partially_cropped",
                                      "edge": ("bottom" if box[3] > fh else "top" if box[1] < 0
                                               else "right" if box[2] > fw else "left"),
                                      "note": "distinguish intentional close-up from staging error"})
    return {"schema_version": ANIMQA_SCHEMA, "geometric": geo, "crops": extra[:50], "status": "evaluated",
            "frame_w": frame_w, "frame_h": frame_h,
            "note": "intentional close-ups may crop; engine does not auto-approve staging"}


def landmarks_from_frame_meta(frame_meta: dict) -> dict:
    """Extract landmark dict from persisted frame_meta.landmarks (pose/skeleton calcs at render time)."""
    out = {}
    for f, m in frame_meta.items():
        lm = m.get("landmarks") or {}
        if lm:
            out[int(f)] = {k: (v[:2] if isinstance(v, (list, tuple)) else v) for k, v in lm.items()}
    return out


def regression_compare(run_a: Path, run_b: Path) -> dict:
    """5.6 Compare two production runs (shot duration, frame hashes, optional metrics files)."""
    from ..runs import compare_runs
    base = compare_runs(run_a, run_b)
    tla = load_json(run_a / "timeline.json") or {}
    tlb = load_json(run_b / "timeline.json") or {}
    shot_dur = {}
    for s in tla.get("shots", []):
        ob = next((x for x in tlb.get("shots", []) if x["shot_id"] == s["shot_id"]), None)
        shot_dur[s["shot_id"]] = {
            "a": s["end_frame"] - s["start_frame"],
            "b": (ob["end_frame"] - ob["start_frame"]) if ob else None,
        }
    def _find_animqa(run: Path):
        cands = [run.parent / "annotations" / run.name / "animqa" / "animqa.json",
                 run / "review" / "animqa.json"]
        for c in cands:
            if c.is_file():
                return c
        return None
    qa, qb = _find_animqa(run_a), _find_animqa(run_b)
    findings = {"a_only": [], "b_only": [], "both": []}
    if qa and qb:
        ja, jb = load_json(qa), load_json(qb)
        sa = {x["id"] for x in (ja.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        sb = {x["id"] for x in (jb.get("contact", {}).get("items") or []) if x.get("status") == "fail"}
        findings = {"a_only": sorted(sa - sb), "b_only": sorted(sb - sa), "both": sorted(sa & sb)}
    return {"schema_version": ANIMQA_SCHEMA, "compare": base, "shot_duration": shot_dur, "finding_delta": findings,
            "side_by_side_contact_sheets": "use storypipe review / animqa --contact-sheet on each run"}


def spacing_by_segment(tl: dict, frame_meta: dict, segments: list[dict], names: list[str] | None = None) -> dict:
    """Weight spacing per landmark and set-up: path length, per-frame distance, velocity, acceleration; runs of zero motion
    are holds; a screen move with an unchanged world point is camera-only. Contour quality is not claimed from landmarks."""
    rows = []
    for sg in segments:
        fr = [f for f in range(sg["start"], sg["end"] + 1) if str(f) in frame_meta or f in frame_meta]
        meta = lambda f: frame_meta.get(str(f)) or frame_meta.get(f) or {}
        nm = names or sorted({k for f in fr for k, v in (meta(f).get("landmarks") or {}).items() if isinstance(v, list)})
        for n in nm:
            pts = [(f, meta(f).get("landmarks", {}).get(n), meta(f).get("landmarks_screen", {}).get(n)) for f in fr]
            pts = [p for p in pts if p[1] is not None]
            if len(pts) < 2:
                continue
            d, holds, cam_only, run = [], [], [], 0
            for (f0, w0, s0), (f1, w1, s1) in zip(pts, pts[1:]):
                dw = ((w1[0] - w0[0]) ** 2 + (w1[1] - w0[1]) ** 2) ** 0.5
                ds = ((s1[0] - s0[0]) ** 2 + (s1[1] - s0[1]) ** 2) ** 0.5 if s0 and s1 else None
                d.append(round(dw, 3))
                if dw < 1e-6 and (ds is None or ds < 1e-6):
                    run += 1
                else:
                    if run:
                        holds.append({"until": f0, "frames": run + 1})
                    run = 0
                if dw < 1e-6 and ds and ds > 1e-6:
                    cam_only.append(f1)
            if run:
                holds.append({"until": pts[-1][0], "frames": run + 1})
            acc = [round(d[i] - d[i - 1], 3) for i in range(1, len(d))]
            rows.append({"segment": sg, "landmark": n, "path_px": round(sum(d), 3), "distance_per_frame": d,
                         "acceleration": acc, "holds": holds, "camera_only_frames": cam_only, "space": "world px"})
    return {"status": "evaluated" if rows else "not_evaluated", "items": rows,
            "reason": None if rows else "no landmarks in frame_meta for the selection"}
