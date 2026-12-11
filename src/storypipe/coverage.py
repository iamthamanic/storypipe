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
"""
from __future__ import annotations

KINDS = ["gesture", "pose", "expression", "look", "movement", "prop", "camera", "effect", "sound", "static", "other"]
DECLARED = ["static", "not_implemented"]
VISUAL_CHANNELS = {"pose", "body", "hand", "expression", "camera_zoom", "effect", "prop", "look", "clip", "cut"}
AUDIO_CHANNELS = {"sfx"}  # (0.4) verified by an audibility check instead of a pixel diff
CHECKED_CHANNELS = VISUAL_CHANNELS | AUDIO_CHANNELS
CUT_INDEX_BASE = 1000  # (0.4) cuts inside a line are checked like events with index 1000 + cut number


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
                          "state": st, "reason": a.get("reason"), "events": evs})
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


def apply_visibility(cov: dict, vis: dict) -> dict:
    """vis: {(shot_id, index): {"visible": bool, "diff": float, ...}} from the counterfactual render check."""
    for it in cov["items"]:
        if it["state"] != "realized":
            continue
        res = [vis.get((e["shot_id"], e["index"])) for e in it["events"] if e["channel"] in CHECKED_CHANNELS]
        res = [r for r in res if r is not None]
        for e in it["events"]:
            r = vis.get((e["shot_id"], e["index"]))
            if r:
                e["visibility"] = r
        it["state"] = "realized_visible" if res and all(r["visible"] for r in res) else "realized_not_visible"
    cov["counts"] = _counts(cov["items"])
    fails = [i for i in cov["items"] if i["required"] and i["state"] in ("missing", "substituted", "realized_not_visible")]
    cov["blocking"] = [f"{i['block']}/{i['id']}: {i['state']}" for i in fails]
    cov["status"] = "fail" if fails or cov["uncovered_direction_text"] or cov["dangling_action_refs"] else "pass"
    cov["final_approval_blockers"] = cov["blocking"] + [f"{i['block']}/{i['id']}: not_implemented" for i in cov["items"]
                                                        if i["required"] and i["state"] == "not_implemented"]
    return cov
