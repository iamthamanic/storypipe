"""Optional character construction rules and hand–prop compatibility checks (0.5.1).

Series data may attach construction / grip metadata to a rig or prop. When the metadata is absent the
result is ``not_evaluated`` — never a hard PASS invented from generic human proportions. Existing
rigs without these fields keep working unchanged. No new IK / mesh architecture.
"""
from __future__ import annotations

HUMAN_STAGES = ()  # placeholder: artistic proportion sheets stay with the character agent


def validate_construction(rig: dict, rules: dict | None = None) -> dict:
    """Validate optional construction rules against a rig dict.

    Expected optional rig keys (all optional):
      construction: {
        reference_proportions: {part: {length|width: number}, ...},
        joints: {name: [x,y]},
        part_sizes: {part: {w,h}},
        laterality: {left: [...], right: [...]},
        hand_orientations: {hand_id: [names]},
        contact_points: {name: {part, at}},
        perspective_refs: {view: {...}},
        tolerance: {length: 0.15, angle_deg: 20}
      }
    """
    rules = rules or rig.get("construction")
    if not rules:
        return {"status": "not_evaluated", "reason": "no construction rules on rig", "checks": []}
    checks = []
    joints = rules.get("joints") or {}
    laterality = rules.get("laterality") or {}
    limbs = (rig.get("skeleton") or {}).get("limbs") or {}
    for side, names in laterality.items():
        for n in names:
            # structural presence only when joints listed; never invent missing coordinates / never `or True`
            if joints:
                if n not in joints:
                    checks.append({"id": f"joint:{n}", "status": "fail",
                                   "detail": f"laterality {side} lists {n} but joints map has no entry"})
                else:
                    checks.append({"id": f"joint:{n}", "status": "pass", "detail": "joint listed"})
            elif n in limbs or any(n == (v.get("hand") if isinstance(v, dict) else None) for v in limbs.values()):
                checks.append({"id": f"joint:{n}", "status": "not_evaluated",
                               "detail": "present on skeleton but no construction.joints coordinates to measure"})
            else:
                checks.append({"id": f"joint:{n}", "status": "fail",
                               "detail": f"laterality {side} lists {n} but neither joints nor skeleton references it"})
    props = rules.get("reference_proportions") or {}
    tol = float((rules.get("tolerance") or {}).get("length", 0.15))
    sizes = rules.get("part_sizes") or {}
    for part, ref in props.items():
        if part not in sizes:
            checks.append({"id": f"proportion:{part}", "status": "not_evaluated", "detail": "no measured part_sizes for comparison"})
            continue
        for dim in ("length", "width"):
            if dim in ref and dim in sizes[part]:
                r, m = float(ref[dim]), float(sizes[part][dim])
                if r <= 0:
                    checks.append({"id": f"proportion:{part}:{dim}", "status": "fail", "detail": "non-positive reference"})
                else:
                    err = abs(m - r) / r
                    checks.append({"id": f"proportion:{part}:{dim}", "status": "pass" if err <= tol else "fail",
                                   "detail": f"err={err:.3f} tol={tol}"})
    fails = [c for c in checks if c["status"] == "fail"]
    status = "fail" if fails else ("pass" if any(c["status"] == "pass" for c in checks) else "not_evaluated")
    return {"status": status, "checks": checks, "fails": len(fails),
            "note": "Cartoon proportions are series-specific; do not treat human averages as universal."}


def hand_prop_compatibility(hand_meta: dict | None, prop_meta: dict | None, *, hand_side: str | None = None,
                            hand_shape: str | None = None) -> dict:
    """Detect grip contradictions when both assets declare explicit metadata.

    hand_meta: {grip_types: [...], side: left|right|either, orientations: [...], shapes_for_grip: {grip: [shapes]}}
    prop_meta: {grip_types: [...], grip_points: {name: [x,y]}, foreground_fingers: bool, preferred_side: ...}
    """
    if not hand_meta or not prop_meta:
        return {"status": "not_evaluated", "reason": "hand and/or prop metadata missing", "issues": []}
    issues = []
    hg = set(hand_meta.get("grip_types") or [])
    pg = set(prop_meta.get("grip_types") or [])
    if hg and pg and not (hg & pg):
        issues.append({"code": "grip_type_mismatch", "hand": sorted(hg), "prop": sorted(pg)})
    side = hand_side or hand_meta.get("side")
    pref = prop_meta.get("preferred_side")
    if side and pref and pref not in ("either", side):
        issues.append({"code": "hand_side_mismatch", "hand_side": side, "prop_preferred": pref})
    shapes = (hand_meta.get("shapes_for_grip") or {})
    if hand_shape and pg:
        allowed = set()
        for g in pg:
            allowed |= set(shapes.get(g) or [])
        if shapes and allowed and hand_shape not in allowed:
            issues.append({"code": "hand_shape_vs_prop", "shape": hand_shape, "allowed": sorted(allowed)})
    if prop_meta.get("requires_over_layer") and not hand_meta.get("has_over_layer"):
        issues.append({"code": "missing_over_layer", "detail": "prop expects foreground fingers; hand glyph has no over layer"})
    return {"status": "fail" if issues else "pass", "issues": issues,
            "note": "Only authoritative when both assets declare metadata; never auto-generates grip art."}


def evaluate_held_event(rig: dict, prop_entry: dict, *, anchor: str, hand_shape: str | None = None) -> dict:
    """Convenience: look up optional construction.hand_meta / prop grip fields for one hold."""
    hand_meta = ((rig.get("construction") or {}).get("hands") or {}).get(anchor) or (rig.get("hand_meta") or {}).get(anchor)
    prop_meta = prop_entry.get("grip") or prop_entry.get("hand_prop") or prop_entry.get("construction")
    return hand_prop_compatibility(hand_meta, prop_meta, hand_side=("left" if "left" in anchor else "right" if "right" in anchor else None),
                                   hand_shape=hand_shape)


def laterality_checks(rigs: dict, plan: dict, frame_meta: dict) -> dict:
    """(0.7) anatomical sides from measured landmarks: rig construction.sides {landmark: left|right} (e.g. an earring anchor
    on the anatomical left). Front view: the actor's left is the viewer's right (+x of the neck); back view: the viewer's
    left. 3/4 and profile views, missing landmarks or missing rules -> not_evaluated (no guessed side)."""
    items = []
    seen = set()
    for f, m in sorted(frame_meta.items(), key=lambda kv: int(kv[0])):
        sh = next((s for s in plan.get("shots", []) if s["shot_id"] == m.get("shot_id")), None)
        if sh is None:
            continue
        lm = m.get("landmarks") or {}
        for a in sh["actors"]:
            rules = ((rigs.get(a["rig"]) or {}).get("construction") or {}).get("sides") or {}
            for name, side in rules.items():
                key = (sh["shot_id"], a["instance_id"], name)
                if key in seen:
                    continue
                seen.add(key)
                p, neck = lm.get(f"{a['instance_id']}:{name}"), lm.get(f"{a['instance_id']}:neck")
                row = {"shot_id": sh["shot_id"], "actor": a["instance_id"], "rig": a["rig"], "view": a["angle"], "landmark": name,
                       "expected": side, "frame": int(f)}
                if a["angle"] not in ("front", "back") or not p or not neck:
                    items.append({**row, "status": "not_evaluated",
                                  "reason": "view is not front/back" if a["angle"] not in ("front", "back") else "landmark or neck missing"})
                    continue
                viewer_right = p[0] > neck[0]
                measured = ("left" if viewer_right else "right") if a["angle"] == "front" else ("right" if viewer_right else "left")
                items.append({**row, "measured": measured, "dx_px": round(p[0] - neck[0], 2),
                              "status": "pass" if measured == side else "fail"})
    st = [i["status"] for i in items]
    agg = "not_evaluated" if not st or all(s == "not_evaluated" for s in st) else "fail" if "fail" in st else \
        "partial" if "not_evaluated" in st else "pass"
    return {"status": agg, "items": items,
            "note": "partial checks are reported per item; a partial result is never aggregated to pass"}
