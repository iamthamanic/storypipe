"""Review packet for humans and external (LLM) visual-QA agents: key frames, storyboard, contact sheet,
automated geometric checks, transcript check and a checklist. Never claims visual approval."""
from __future__ import annotations

import difflib
import shutil
from pathlib import Path

from .align import norm, normalize_recognised, tokens


def _overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def _inside(a, box):
    return a[0] >= box[0] and a[1] >= box[1] and a[2] <= box[2] and a[3] <= box[3]


def key_frames(tl: dict) -> list[dict]:
    out = []
    for s in tl["shots"]:
        a, b = s["start_frame"], s["end_frame"] - 1
        picks = sorted({a, (a + b) // 2, b})
        for i, f in enumerate(picks):
            out.append({"shot_id": s["shot_id"], "frame": f, "role": ["first", "mid", "last"][i] if len(picks) == 3 else "key"})
    if tl["black_from_frame"] < tl["total_frames"]:
        out.append({"shot_id": "BLACK", "frame": tl["black_from_frame"], "role": "tail_black"})
    return out


def storyboard(tiles: list[tuple[Path, str]], out: Path, cols=4, width=270, title=""):
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(14)
    ims = []
    for p, label in tiles:
        im = Image.open(p).convert("RGB")
        h = int(im.height * width / im.width)
        ims.append((im.resize((width, h)), label))
    th = max(i.height for i, _ in ims) + 62
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (width + 10) + 10, rows * th + 40), "#1e1b20")
    d = ImageDraw.Draw(sheet)
    d.text((10, 10), title, fill="#fff1d2", font=ImageFont.load_default(18))
    for i, (im, label) in enumerate(ims):
        x, y = 10 + (i % cols) * (width + 10), 40 + (i // cols) * th
        sheet.paste(im, (x, y))
        for k, ln in enumerate(label.split("\n")[:3]):
            d.text((x, y + im.height + 4 + k * 17), ln[:40], fill="#fff1d2", font=font)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


def _meta_design_size(m: dict, frame_w: int | None, frame_h: int | None) -> tuple[int, int]:
    """Return the coordinate space dimensions matching heads/bodies in frame_meta (design space)."""
    dw = int(m.get("design_w") or 0)
    dh = int(m.get("design_h") or 0)
    if dw and dh:
        return dw, dh
    return int(frame_w or m.get("frame_w") or 0), int(frame_h or m.get("frame_h") or 0)


def geometric_checks(tl, plan, frame_meta, safe, cameras=None, frame_w: int | None = None, frame_h: int | None = None) -> list[dict]:
    """frame_meta[f] = {caption_bbox, heads{iid: box}, frame_w?, frame_h?}. Uses actual resolution — never hardcodes 1080×1920."""
    res = []
    if not frame_meta:
        return [{"id": "geometric_meta", "status": "not_evaluated", "reason": "no frame_meta — refuse geometric PASS"}]
    cap_box, crit = safe["caption_box"], safe["critical_box"]
    over_face, out_box = [], []
    for f, m in frame_meta.items():
        cb = m.get("caption_bbox")
        if not cb:
            continue
        box = m.get("caption_box") or cap_box
        if not _inside(cb, crit) or not _inside(cb, [box[0] - 4, box[1] - 4, box[2] + 4, box[3] + 4]):
            out_box.append(f)
        for iid, hb in m.get("heads", {}).items():
            if _overlap(cb, hb):
                over_face.append((f, iid))
    res.append({"id": "captions_inside_caption_box", "status": "pass" if not out_box else "fail", "frames": out_box[:20]})
    res.append({"id": "captions_not_over_faces", "status": "pass" if not over_face else "fail",
                "frames": [f"{f}:{i}" for f, i in over_face[:20]], "method": "caption bbox vs head boxes from rig metadata"})
    crop = []
    for f, m in frame_meta.items():
        fw, fh = _meta_design_size(m, frame_w, frame_h)
        if not fw or not fh:
            continue
        for iid, hb in m.get("heads", {}).items():
            allow = (cameras or {}).get((m.get("camera") or {}).get("preset"), {}).get("allow_head_crop", False)
            if not allow and m.get("focus_ids") and iid in m["focus_ids"] and (hb[0] < 0 or hb[2] > fw or hb[1] < 0 or hb[3] > fh):
                crop.append(f"{f}:{iid}")
    res.append({"id": "focus_heads_fully_in_frame", "status": "pass" if not crop else "warn", "frames": crop[:20]})
    # (0.3) bodies cut off by the frame edge (world/group shots), body overlap, busy captions without plate
    cut, over, busy = [], [], []
    for f, m in frame_meta.items():
        mode = (m.get("camera") or {}).get("mode")
        bodies = m.get("bodies") or {}
        fw, fh = _meta_design_size(m, frame_w, frame_h)
        if mode in ("world", "group") and fw and fh:
            for iid, b in bodies.items():
                w = b[2] - b[0]
                if w > 0 and (min(b[2], fw) - max(b[0], 0)) / w < 0.9 and (min(b[2], fw) - max(b[0], 0)) > 0:
                    cut.append(f"{m['shot_id']}:{iid}")
            ids = sorted(bodies)
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    a, b = bodies[ids[i]], bodies[ids[j]]
                    ix = min(a[2], b[2]) - max(a[0], b[0])
                    if ix > 0.35 * min(a[2] - a[0], b[2] - b[0]):
                        over.append(f"{m['shot_id']}:{ids[i]}+{ids[j]}")
        ch = m.get("caption_choice") or {}
        if ch.get("scores"):
            s = ch["scores"][ch.get("index", 0)]
            if s["busy"] > 0.16 and not ch.get("plate_reason"):
                busy.append(f"{m['shot_id']}")
    uniq = lambda xs: sorted(set(xs))
    res.append({"id": "bodies_inside_frame", "status": "pass" if not cut else "warn", "items": uniq(cut)[:20],
                "method": "body box (rig body_box) >= 90% inside frame in world/group shots"})
    res.append({"id": "actors_not_overlapping", "status": "pass" if not over else "warn", "items": uniq(over)[:20],
                "method": "body boxes overlap <= 35% of the narrower body"})
    res.append({"id": "captions_readable_backdrop", "status": "pass" if not busy else "warn", "items": uniq(busy)[:20],
                "method": "edge density in the chosen caption box; plate applied above threshold"})
    # captions only while spoken
    step = tl["samples_per_frame"]
    bad = []
    for c in tl["captions"]:
        ln = next(l for l in tl["lines"] if l["line_id"] == c["line_id"])
        if c["start_frame"] * step < ln["start_sample"] - step or c["end_frame"] * step > ln["end_sample"] + int(0.5 * tl["sample_rate"]):
            bad.append(" ".join(c["words"]))
    res.append({"id": "captions_only_while_spoken", "status": "pass" if not bad else "fail", "chunks": bad})
    lens = [len(c["words"]) for c in tl["captions"]]
    res.append({"id": "caption_chunk_sizes", "status": "pass" if all(1 <= n <= 5 for n in lens) else "fail",
                "sizes": lens, "single_word_chunks": [c["words"][0] for c in tl["captions"] if len(c["words"]) == 1]})
    tail = tl["total_frames"] - tl["black_from_frame"]
    res.append({"id": "outro_cut_to_black", "status": "pass" if tail > 0 else "warn", "black_frames": tail})
    return res


def transcript_check(script_text: str, recognised: str) -> dict:
    a = [norm(t) for t in tokens(script_text)]
    b = [norm(t) for r in normalize_recognised([{"word": x, "start": 0.0, "end": 0.0} for x in recognised.split()])
         for t in tokens(r["word"])]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    edits = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")
    wer = edits / max(1, len(a))
    diffs = [{"op": op, "script": " ".join(a[i1:i2]), "heard": " ".join(b[j1:j2])} for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal"]
    return {"wer": round(wer, 3), "script_words": len(a), "heard_words": len(b), "diffs": diffs,
            "status": "pass" if wer <= 0.1 else "warn" if wer <= 0.2 else "fail"}
