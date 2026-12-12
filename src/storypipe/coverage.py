"""(0.3) Action Coverage: every visually relevant direction item of an episode is mapped to an executable outcome and,
after rendering, verified for a visible effect. Generic (no series knowledge): it only reads plan data.

Authoring (contract 3.2): block.actions = [{id, text, kind, required?, status?, reason?}], and events carry "action": <id>.
Planned states (before render):
  realized        - one or more resolved events implement it (none substituted)
  substituted     - its events resolved only through a coverage substitution (e.g. requested pose -> neutral)
  static          - declared deliberately static (needs reason)
  not_implemented - declared not implemented (needs reason; blocks final approval when required)
  missing         - required, no events, no declaration
After render, realized events are checked by a counterfactual render (frame with vs. without the event):
  realized_visible / realized_not_visible.
(0.5) Coverage stages: a visible pixel change is not proof that the intended action reads. Every item carries
  stages = {executed, visible_change, correct_target, kind_match, components, recognizable, staged_correctly,
            artistic_review, final_approval}
The first five are automatic (objective): the events ran; they changed pixels; the change lies on the intended character
(actor events: share of changed pixels inside the target's on-screen body box); the event channels fit the action kind
(a jump does not realise an expression, a camera warp does not realise a pose); every declared component
(action.components, e.g. ["expression", "hand"]) is realised by its own visible event. The last four are human review
stages, read from the episode's optional visual_review {action_id: {recognizable, staged_correctly, artistic_review,
final_approval, by, note}}; without an entry they stay "pending_human" and are listed as final-approval blockers.
"""
from __future__ import annotations

KINDS = ["gesture", "pose", "expression", "look", "movement", "prop", "camera", "effect", "sound", "static", "other"]
DECLARED = ["static", "not_implemented"]
# (0.8.1) view is a visual channel (head/body drawing swap) — must be counterfactual-checked.
# contact is diagnostic / constraint metadata by default (see contact_role); not a pixel channel.
VISUAL_CHANNELS = {"pose", "body", "hand", "expression", "camera_zoom", "effect", "prop", "look", "clip", "cut", "view"}
AUDIO_CHANNELS = {"sfx"}  # (0.4) verified by an audibility check instead of a pixel diff
DIAGNOSTIC_CHANNELS = {"contact"}  # measured by animqa contact_checks; not counterfactual visibility
CHECKED_CHANNELS = VISUAL_CHANNELS | AUDIO_CHANNELS
CUT_INDEX_BASE = 1000  # (0.4) cuts inside a line are checked like events with index 1000 + cut number
# (0.5) which event channels can realise an action kind / component
KIND_CHANNELS = {"expression": {"expression"}, "gesture": {"pose", "hand", "clip", "body"}, "pose": {"pose", "clip", "body"},
                 "look": {"look"}, "movement": {"body", "pose", "clip", "prop", "view"}, "prop": {"prop", "hand", "pose", "clip"},
                 "camera": {"camera_zoom", "cut"}, "effect": {"effect"}, "sound": {"sfx"}, "hand": {"hand", "pose", "clip"},
                 "body": {"body", "pose", "clip"}, "view": {"view"}}
HUMAN_STAGES = ("recognizable", "staged_correctly", "artistic_review", "final_approval")
ON_TARGET_MIN = 0.5


def figure_alpha(layers: dict, iid: str, w: int = 216, h: int = 384):
    """(0.5.1) boolean mask of the pixels actor iid covers in a composed frame (compose_svg layers_out): its figure cut from
    the frame (compose.figure_svg) rasterised on a transparent canvas; alpha > 0, so black figure pixels are geometry."""
    import io

    import cairosvg
    import numpy as np
    from PIL import Image

    from .compose import figure_svg

    svg = figure_svg(layers, iid)
    if svg is None:
        return np.zeros((h, w), dtype=bool)
    png = cairosvg.svg2png(bytestring=svg, output_width=w, output_height=h)
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[..., 3] > 0


def figure_states(target: str, frames, boxes_of, frame_w: int, frame_h: int, w: int = 216, h: int = 384):
    """(0.5.1) [(target alpha, [alphas of the actors drawn in front of it that can overlap it])] per compared frame for
    figure_on_target_share, plus the number of figure rasters. frames: dicts with "layers" (compose_svg layers_out);
    boxes_of(frame) -> on-screen body boxes. An actor in front is rasterised only when its posed box meets the target's mask."""
    import numpy as np

    out, n = [], 0
    for f in frames:
        lay = f["layers"]
        tm = figure_alpha(lay, target, w, h)
        n += 1
        front = []
        order = lay.get("order") or []
        later = order[order.index(target) + 1:] if target in order else []
        if later and tm.any():
            boxes = boxes_of(f)
            ys, xs = np.nonzero(tm)
            kx, ky = w / frame_w, h / frame_h
            for o in later:
                b = boxes.get(o)
                if not b:
                    continue
                mx, my = 0.15 * (b[2] - b[0]), 0.15 * (b[3] - b[1])  # same margin as the box check: props/outfits overhang
                if (b[0] - mx) * kx <= xs.max() + 1 and (b[2] + mx) * kx >= xs.min() - 1 and (b[1] - my) * ky <= ys.max() + 1 \
                        and (b[3] + my) * ky >= ys.min() - 1:
                    front.append(figure_alpha(lay, o, w, h))
                    n += 1
        out.append((tm, front))
    return out, n


def figure_on_target_share(d, states: list, dilate: int = 2):
    """(0.5.1) share of the changed pixels that lie on the target's visible figure in either compared state.

    ``states`` = [(target_alpha, [alpha of every actor drawn in front of the target]), ...] for the event frame and the
    counterfactual frame, all boolean masks at the raster size of ``d``. Alpha comes from the actor rendered alone on a
    transparent canvas, so dark or black figure pixels count as geometry. Where the target is covered by a later actor it does
    not own the pixel; where it moved away (background revealed) the counterfactual state still owns it. Dilated by
    ``dilate`` px for anti-aliased outlines. Returns None when nothing changed."""
    import numpy as np

    ch = d > 12
    n = int(ch.sum())
    if n == 0:
        return None
    region = np.zeros(ch.shape, dtype=bool)
    for tgt, front in states:
        if tgt is None:
            continue
        vis = tgt.copy()
        for o in front:
            vis &= ~o
        region |= vis
    for _ in range(dilate):
        g = region.copy()
        g[1:, :] |= region[:-1, :]; g[:-1, :] |= region[1:, :]; g[:, 1:] |= region[:, :-1]; g[:, :-1] |= region[:, 1:]
        region = g
    return float((ch & region).sum()) / n


def exclusive_on_target_share(d, boxes: dict, target: str, frame_w: int, frame_h: int, margin: float = 0.15):
    """Share of changed pixels exclusively assigned to ``target``'s on-screen box (+margin).

    Fallback for correct_target when the figure masks cannot be rendered (see figure_on_target_share). Changed pixels that fall in overlapping actor
    boxes are contested and do not count toward a PASS. A change dominated by another actor yields a
    share below ``ON_TARGET_MIN``. Returns None when there is no change or no target box.
    ``d`` is an absolute-diff raster (int16); ``boxes`` maps instance_id -> [x0,y0,x1,y1] in frame space.
    """
    import numpy as np

    box = boxes.get(target)
    ch = d > 12
    n = int(ch.sum())
    if not box or n == 0:
        return None
    h, w = ch.shape
    kx, ky = w / frame_w, h / frame_h

    def _box_mask(b):
        m = np.zeros((h, w), dtype=bool)
        if not b:
            return m
        bw, bh = b[2] - b[0], b[3] - b[1]
        x0, x1 = int(max(0, (b[0] - margin * bw) * kx)), int(min(w, (b[2] + margin * bw) * kx + 1))
        y0, y1 = int(max(0, (b[1] - margin * bh) * ky)), int(min(h, (b[3] + margin * bh) * ky + 1))
        m[y0:y1, x0:x1] = True
        return m

    masks = {iid: _box_mask(b) for iid, b in boxes.items()}
    tgt_m = masks.get(target)
    if tgt_m is None:
        return None
    others = [m for iid, m in masks.items() if iid != target]
    overlap = np.zeros_like(ch) if not others else np.logical_or.reduce(others)
    exclusive = ch & tgt_m & ~overlap
    contested = ch & tgt_m & overlap
    exclusive_n = int(exclusive.sum())
    if exclusive_n == 0:
        return min(float(contested.sum()) / n, ON_TARGET_MIN - 1e-6) if contested.any() else 0.0
    other_ex = max((int((ch & m & ~tgt_m).sum()) for iid, m in masks.items() if iid != target), default=0)
    share = exclusive_n / n
    if other_ex > exclusive_n:
        return min(share, ON_TARGET_MIN - 1e-6)
    return share


def planned_coverage(ep: dict, plan: dict) -> dict:
    shots = {s["shot_id"]: s for s in plan["shots"]}
    by_action = {}
    for s in plan["shots"]:
        for e in s.get("events", []):
            if e.get("action"):
                by_action.setdefault(e["action"], []).append({"shot_id": s["shot_id"], "index": e["index"], "channel": e["channel"],
                                                              "value": e.get("value"), "requested": e.get("requested"),
                                                              "substituted": bool(e.get("substituted"))})
    for s in plan["shots"]:  # (0.4) a cut (second camera set-up inside a line) can realise a camera action
        for i, c in enumerate(s.get("cuts") or []):
            if c.get("action"):
                by_action.setdefault(c["action"], []).append({"shot_id": s["shot_id"], "index": CUT_INDEX_BASE + i, "channel": "cut",
                                                              "value": c["camera"], "requested": c.get("camera_requested"),
                                                              "substituted": c["camera"] != c.get("camera_requested", c["camera"])})
    for s in plan["shots"]:  # line-level pose (line.pose + line.action) realises an action through the speaker's pose
        if s.get("line_action"):
            sp = next((a for a in s["actors"] if a["instance_id"] == s["speaker"]), None)
            req = s.get("line_pose_requested")
            by_action.setdefault(s["line_action"], []).append({"shot_id": s["shot_id"], "index": -1, "channel": "pose", "value": sp and sp["pose"],
                                                                "requested": req, "substituted": bool(sp and req and sp["pose"] != req)})
    items, uncovered_text = [], []
    for b in ep["blocks"]:
        acts = b.get("actions") or []
        if (b.get("direction") or "").strip() and not acts:
            uncovered_text.append({"block": b["id"], "direction": b["direction"]})
        for a in acts:
            evs = by_action.get(a["id"], [])
            req = a.get("required", True)
            if a.get("status") in DECLARED:
                st = a["status"]
            elif evs and all(not e["substituted"] for e in evs):
                st = "realized"
            elif evs:
                st = "substituted"
            else:
                st = "missing"
            items.append({"block": b["id"], "id": a["id"], "text": a.get("text", ""), "kind": a.get("kind", "other"), "required": req,
                          "state": st, "reason": a.get("reason"), "events": evs, "components": a.get("components") or []})
    known = {a["id"] for b in ep["blocks"] for a in (b.get("actions") or [])}
    dangling = sorted(k for k in by_action if k not in known)
    fails = [i for i in items if i["required"] and i["state"] in ("missing", "substituted")]
    return {"schema_version": "1.0", "items": items, "uncovered_direction_text": uncovered_text, "dangling_action_refs": dangling,
            "counts": _counts(items), "status": "fail" if fails or uncovered_text or dangling else "pass",
            "blocking": [f"{i['block']}/{i['id']}: {i['state']}" for i in fails]}


def _counts(items):
    c = {}
    for i in items:
        c[i["state"]] = c.get(i["state"], 0) + 1
    return c


def _stages(it: dict, vis: dict, review: dict) -> dict:
    """(0.5) separated coverage stages for one item (see module doc)."""
    evs = it["events"]
    st = {"executed": it["state"] in ("realized", "realized_visible", "realized_not_visible") and bool(evs) or None}
    if it["state"] in DECLARED:
        st["executed"] = None
    checked = [(e, vis.get((e["shot_id"], e["index"]))) for e in evs if e["channel"] in CHECKED_CHANNELS]
    checked = [(e, r) for e, r in checked if r is not None]
    st["visible_change"] = (all(r["visible"] for _, r in checked) if checked else None)
    tg = [r.get("on_target") for _, r in checked if r.get("on_target") is not None]
    st["correct_target"] = (all(tg) if tg else None)
    kind = it.get("kind", "other")
    ok_ch = KIND_CHANNELS.get(kind)
    if ok_ch is None or not evs:
        st["kind_match"] = None
    else:
        fit = [(e, r) for e, r in checked if e["channel"] in ok_ch]
        st["kind_match"] = bool(fit) and all(r["visible"] for _, r in fit)
    comps = it.get("components") or []
    if comps:
        cres = {}
        for c in comps:
            fit = [(e, r) for e, r in checked if e["channel"] in KIND_CHANNELS.get(c, {c})]
            cres[c] = bool(fit) and all(r["visible"] for _, r in fit)
        st["components"] = cres
    else:
        st["components"] = None
    rv = review.get(it["id"]) or {}
    for h in HUMAN_STAGES:
        v = rv.get(h)
        st[h] = "pending_human" if v is None else bool(v)
    return st


def apply_visibility(cov: dict, vis: dict, review: dict | None = None) -> dict:
    """vis: {(shot_id, index): {"visible": bool, "diff": float, "on_target"?: bool, ...}} from the counterfactual render check.
    review: the episode's optional visual_review (human stages).

    (0.8.1) Pure diagnostic contact (no visual channel) is not judged by counterfactual pixels — that would be
    invisibly "not_visible" even when the contact measure is correct. Sit pose visibility must come from pose/clip.
    """
    review = review or {}
    for it in cov["items"]:
        if it["state"] == "realized":
            visual_evs = [e for e in it["events"] if e["channel"] in CHECKED_CHANNELS]
            diag_evs = [e for e in it["events"] if e["channel"] in DIAGNOSTIC_CHANNELS]
            res = [vis.get((e["shot_id"], e["index"])) for e in visual_evs]
            res = [r for r in res if r is not None]
            for e in it["events"]:
                r = vis.get((e["shot_id"], e["index"]))
                if r:
                    e["visibility"] = r
            if visual_evs:
                it["state"] = "realized_visible" if res and all(r["visible"] for r in res) else "realized_not_visible"
            elif diag_evs:
                # Diagnostic-only: executed + contact measure is separate (animqa); not a visibility fail.
                it["state"] = "realized"
                it["reason"] = (it.get("reason") or
                                "contact-only action: diagnostic requirement (animqa contact_checks); "
                                "visible sit/pose must be a pose/clip event")
            else:
                it["state"] = "realized_not_visible"
        it["stages"] = _stages(it, vis, review)
        if it["state"] == "realized_visible":
            s_ = it["stages"]
            if s_["kind_match"] is False or (s_["components"] and not all(s_["components"].values())):
                it["state"] = "realized_wrong_kind"
            elif s_["correct_target"] is False:
                it["state"] = "realized_off_target"
    cov["counts"] = _counts(cov["items"])
    fails = [i for i in cov["items"] if i["required"] and i["state"] in ("missing", "substituted", "realized_not_visible",
                                                                          "realized_wrong_kind", "realized_off_target")]
    cov["blocking"] = [f"{i['block']}/{i['id']}: {i['state']}" for i in fails]
    cov["status"] = "fail" if fails or cov["uncovered_direction_text"] or cov["dangling_action_refs"] else "pass"
    cov["final_approval_blockers"] = cov["blocking"] + [f"{i['block']}/{i['id']}: not_implemented" for i in cov["items"]
                                                        if i["required"] and i["state"] == "not_implemented"]
    pend = [f"{i['block']}/{i['id']}" for i in cov["items"] if any(i["stages"].get(h) != True for h in HUMAN_STAGES)]
    cov["human_review_pending"] = pend
    cov["stage_counts"] = {k: {"true": sum(i["stages"].get(k) is True for i in cov["items"]),
                               "false": sum(i["stages"].get(k) is False for i in cov["items"]),
                               "n/a": sum(i["stages"].get(k) is None for i in cov["items"]),
                               "pending_human": sum(i["stages"].get(k) == "pending_human" for i in cov["items"])}
                           for k in ("executed", "visible_change", "correct_target", "kind_match") + HUMAN_STAGES}
    cov["final_approval_blockers"] += [f"{x}: human review pending" for x in pend]
    cov["note"] = ("Automatic stages prove that events ran, changed pixels on the intended character and fit the action kind. "
                   "They do not prove that the action reads or is well staged: that is the human visual review.")
    return cov
