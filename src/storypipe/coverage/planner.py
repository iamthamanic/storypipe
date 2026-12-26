"""Planned coverage calculation, stage breakdown, and visibility updates."""
from __future__ import annotations

from .metrics import CHECKED_CHANNELS, CUT_INDEX_BASE, DECLARED, DIAGNOSTIC_CHANNELS, HUMAN_STAGES, KIND_CHANNELS


def planned_coverage(ep: dict, plan: dict) -> dict:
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
