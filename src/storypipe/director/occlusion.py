"""Prop anchor/grip validation, contact phases, view combinations, and occlusion checks."""
from __future__ import annotations

from .. import rigmotion as rm
from ..errors import StoryPipeError
from .staging import _rect_cover


CONTACT_KINDS = ["grab", "carry", "place", "release", "tap", "scroll", "table", "hip", "seat", "foot", "touch"]


def _has_prop_anchor(rig: dict, angle: str, anchor: str) -> bool:
    """True if the rig can resolve a prop hold at `anchor` for `angle`.

    Accepts (in order): joint-hierarchy wrist (hand_r / right_hand / …), legacy skeleton.limbs hand ids,
    and explicit rig.anchors[name].at[angle]. Joint hands do not require a legacy anchors entry.
    """
    jn, _ = rm._hand_joint_names(anchor)
    joints = ((rig.get("skeleton") or {}).get("joints") or {})
    if jn and jn in joints:
        return True
    limbs = (rig.get("skeleton") or {}).get("limbs") or {}
    if isinstance(limbs, dict) and anchor in {ld.get("hand") for ld in limbs.values() if isinstance(ld, dict)}:
        return True
    return angle in (((rig.get("anchors") or {}).get(anchor) or {}).get("at") or {})


def _check_grip(library, props: list, pid: str, grip: str, where: str):
    row = next((q for q in props if (q.get("prop_id") or q["requested"]) == pid), None)
    grips = (library.get(row["asset_id"]).get("grips") or {}) if row else {}
    if grip not in grips:
        raise StoryPipeError("PROP_GRIP", f"{where}: prop {pid} has no grip {grip} (library props.<id>.views.<view>.grips: {sorted(grips)})")
    g = grips[grip]
    # (0.8.1 / SPX-06) optional grip class S/M/L vs declared diameter (±10 %)
    cls, dia = g.get("class"), g.get("diameter_px")
    class_px = {"S": 9.0, "M": 23.0, "L": 35.0}
    if cls in class_px and dia is not None:
        nom = class_px[cls]
        if abs(float(dia) - nom) > 0.10 * nom:
            raise StoryPipeError("PROP_GRIP_CLASS", f"{where}: grip {grip} class {cls} expects diameter ~{nom}px (±10 %), got {dia}")


def _resolve_contact(value: str, actor: dict, by_id: dict, props: list, bg, block: dict, library, where: str) -> dict:
    """(0.7) contact value '<anchor>@<target>': anchor = a landmark of the target actor (hand id, rig anchor, hip, neck,
    ground, joint:<name>, walk-cycle foot); target = prop:<id> (its grip point) | bg:<contact point of the background view>
    (world px, resolved here) | ground (the actor's ground line) | <actor id>:<landmark>.
    (0.8.1 / SPX-13) prop:<id>:seat uses the prop view's seat_surface (y + x span) as target_xy at seat centre."""
    anchor, sep, target = value.partition("@")
    if not sep or not anchor or not target:
        raise StoryPipeError("EVENT_VALUE", f"{where}: contact value must be <anchor>@<target>, got {value!r}")
    out = {"contact_anchor": f"{actor['instance_id']}:{anchor}"}
    kind, _, rest = target.partition(":")
    if kind == "prop":
        bits = rest.split(":")
        pid = bits[0]
        row = next((q for q in props if (q.get("prop_id") or q["requested"]) == pid), None)
        if row is None:
            raise StoryPipeError("EVENT_TARGET", f"{where}: contact target prop {pid} is not a prop of block {block['id']}")
        if len(bits) > 1 and bits[1] == "seat":  # SPX-13 seat_surface on the prop view
            meta = library.get(row["asset_id"]) or {}
            seat = meta.get("seat_surface")
            if not seat or seat.get("y") is None:
                raise StoryPipeError("SEAT_SURFACE", f"{where}: prop {pid} has no seat_surface {{y, x:[lo,hi]}} on its view")
            xs = seat.get("x") or [0, 0]
            # Prop-local seat centre; world conversion uses the prop transform at measure time
            # (layout scale/translate, hold/place). Diagnostic contact vs enforced motion vs sit pose
            # are distinct — target_xy alone is not a solver constraint.
            local = [(float(xs[0]) + float(xs[1])) / 2.0, float(seat["y"])]
            out.update(contact_target=f"prop:{pid}:seat",
                       seat_local=local,
                       target_xy=local,  # provisional; timeline/produce rewrite to world via prop matrix
                       kind=out.get("kind") or "seat",
                       contact_role="diagnostic")
        else:
            out["contact_target"] = f"prop:{pid}"
    elif kind == "bg":
        pts = (library.get(f"background/{bg['id']}/{bg['view']}/back").get("contacts") or {}) if bg else {}
        if rest not in pts:
            raise StoryPipeError("EVENT_TARGET", f"{where}: background has no contact point {rest} (library backgrounds.<id>.contacts.<view>)")
        out.update(contact_target=f"bg:{rest}", target_xy=[float(v) for v in pts[rest]])
    elif target == "ground":
        out["contact_target"] = f"{actor['instance_id']}:ground_line"
    elif kind in by_id and rest:
        out["contact_target"] = f"{kind}:{rest}"
    else:
        raise StoryPipeError("EVENT_VALUE", f"{where}: contact target must be prop:<id>[:seat] | bg:<point> | ground | <actor>:<landmark>, got {target!r}")
    return out


def _view_event_span(ev: dict) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Return a comparable (start, end) symbolic key for view event overlap checks within a shot."""
    at = ev.get("at") or {}
    end = ev.get("until") or ev.get("end")
    edge_rank = {"start": 0, "word_start": 1, "word_end": 2, "end": 3}
    s_edge = str(at.get("edge") or "start")
    s_wi = int(at.get("word_index") or 0)
    s_off = int(at.get("offset_ms") or 0)
    s_key = (edge_rank.get(s_edge, 0), s_wi, s_off)
    if isinstance(end, dict):
        e_edge = str(end.get("edge") or "end")
        e_wi = int(end.get("word_index") or 999999)
        e_off = int(end.get("offset_ms") or 0)
        e_key = (edge_rank.get(e_edge, 3), e_wi, e_off)
    elif ev.get("duration_frames") is not None and s_edge == "word_start":
        e_key = (s_key[0] + 1, s_wi, s_off)
    else:
        # Unbounded view event stays active until the end of the shot.
        e_key = (9, 999999, 0)
    return s_key, e_key


def _check_combined_views(events: list[dict], by_id: dict, library, where: str) -> None:
    """Fail planning when overlapping head:/body: view events form an unsupported view_combinations pair."""
    by_actor: dict[str, list[tuple[str, str, tuple, tuple]]] = {}
    for ev in events:
        if ev.get("channel") != "view":
            continue
        tgt_id = ev.get("target")
        if not tgt_id:
            continue
        part, _, v = str(ev.get("value", "")).rpartition(":")
        if part not in ("head", "body"):
            continue
        s_key, e_key = _view_event_span(ev)
        by_actor.setdefault(tgt_id, []).append((part, v, s_key, e_key))
    actor_by_iid = {a["instance_id"]: a for a in by_id.values()}
    for iid, items in by_actor.items():
        tgt = actor_by_iid.get(iid)
        if not tgt:
            continue
        vrig = library.rig(tgt["rig"])
        combos = vrig.get("view_combinations") or {}
        heads = [(v, s, e) for p, v, s, e in items if p == "head"]
        bodies = [(v, s, e) for p, v, s, e in items if p == "body"]
        for bv, bs, be in bodies:
            for hv, hs, he in heads:
                if bs < he and hs < be and hv != bv and hv not in (combos.get(bv) or []):
                    raise StoryPipeError(
                        "VIEW_COMBINATION",
                        f"{where}: rig {tgt['rig']} does not allow overlapping head:{hv} on body:{bv} (view_combinations)",
                    )


def _check_view(rig: dict, rig_id: str, view: str, where: str, head: bool = False):
    if view not in rig["angles"]:
        raise StoryPipeError("MISSING_VIEW", f"{where}: rig {rig_id} has no view {view} (needed before render)")


def _view_fields(a: dict, rig: dict, rig_id: str, angle: str, where: str) -> dict:
    """(0.6) blocks[].actors[].head_view: a head drawn from another view of the same rig. The rig must list the combination in
    view_combinations {body_view: [head views]} (an unlisted combination is a planning error, not a silent mix)."""
    hv = a.get("head_view")
    if not hv or hv == angle:
        return {}
    _check_view(rig, rig_id, hv, where, head=True)
    allowed = (rig.get("view_combinations") or {}).get(angle) or []
    if hv not in allowed:
        raise StoryPipeError("VIEW_COMBINATION", f"{where}: rig {rig_id} does not allow head view {hv} on body view {angle} "
                                                 f"(rig view_combinations.{angle} = {allowed})")
    return {"head_view": hv}


def _secondary_fields(a: dict, rig: dict, angle: str, anim: dict, library, rig_id: str) -> dict:
    """(0.6) when animation.secondary is on, copy the data the timeline needs for the secondary pass (rig joints with a
    secondary spec, facing of the view, torso/head/root of every pose) into the resolved actor. Off by default."""
    if not anim.get("secondary") or a.get("secondary") is False:
        return {}
    joints = {n: j["secondary"] for n, j in ((rig.get("skeleton") or {}).get("joints") or {}).items() if j.get("secondary")}
    if not joints:
        return {}
    from ..svgsafe import read_svg
    W = rm.file_wrapper(read_svg(library.resolve(f"character/{rig_id}/{angle}/base")[1]))
    poses = {n: {k: v for k, v in (rm.pose_spec(rig, n, angle) or {}).items() if k in ("torso", "head", "root")}
             for n in rm.pose_names(rig)}
    return {"secondary": {"joints": joints, "facing": rm.facing_of(rig, angle, W), "poses": poses}}


def _prop_occlusion(shot_id, speaker_id, focus_id, actors, props, library, W, H, cfg) -> list[dict]:
    """(0.3) a front world prop that hides another actor's head (or most of its body) is drawn behind all actors."""
    from ..compose import body_box, head_box, prop_matrix
    out = []
    by_id = {a["instance_id"]: a for a in actors}
    sh = {"speaker": speaker_id, "focus": focus_id}
    for p in props:
        lay = p["layout"]
        if lay.get("space") == "screen" or lay.get("z", "front") in ("behind", "back", "foreground") or lay.get("allow_cover"):
            continue
        _, sc, tx, ty = prop_matrix(p, sh, library, W, H, by_id)
        vb = library.get(p["asset_id"])["viewBox"]
        pb = [tx + vb[0] * sc, ty + vb[1] * sc, tx + (vb[0] + vb[2]) * sc, ty + (vb[1] + vb[3]) * sc]
        who = lay.get("attach", "speaker")
        owner = speaker_id if who == "speaker" else focus_id if who == "focus" else who
        for a in actors:
            if a["instance_id"] == owner:
                continue
            rig = library.rig(a["rig"])
            hc = _rect_cover(pb, head_box(a, rig, W, H))
            bc = _rect_cover(pb, body_box(a, rig, W, H))
            if hc > cfg["prop_head_cover_max"] or bc > cfg["prop_body_cover_max"]:
                p["layout"] = {**lay, "z": "back"}
                out.append({"shot": shot_id, "prop": p["requested"], "kind": "z_back", "from": lay.get("z", "front"), "to": "back",
                            "covers": a["instance_id"], "head_cover": round(hc, 3), "body_cover": round(bc, 3)})
                break
    return out
