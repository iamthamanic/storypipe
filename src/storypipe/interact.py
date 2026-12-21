"""(0.4) Prop interaction state: props held by a hand/anchor, released, thrown, dropped, placed, hidden.

Contract 3.3: block props may start held ("held_by": {"actor", "anchor"}); events on channel "prop" (target = block prop id):
  hold:<actor>:<anchor>[:<grip>]   attach to an actor anchor (hand id such as right_hand, or a rig anchor such as face);
                          (0.7) optional named grip point of the prop
  release                 let go: the prop stays exactly where it was at the release frame
  throw[:dx,dy]           ballistic arc from the release position (world px, default 520*facing, 260) with spin
  drop                    falls to the holder's ground line
  place:<x>,<y>           moves to a normalised world position over the event window
  hide | show
(0.5.1) A hidden prop has no on-screen position: hold makes it appear in the hand without a tween; release / throw / drop /
place of a hidden prop fail with PROP_STATE (show or hold it first). A visible prop (layout, free, placed) tweens into the hand
from where it really is.
Every transition starts from the prop's actual position at the transition frame (no jumps): the state records how to
recompute that position (the holder's body state at that frame), and compose resolves it. Pure data; no character knowledge.
"""
from __future__ import annotations

from .errors import StoryPipeError

VERBS = ["hold", "release", "throw", "drop", "place", "hide", "show"]


def parse_value(v: str) -> dict:
    s = str(v)
    verb, _, rest = s.partition(":")
    if verb not in VERBS:
        raise StoryPipeError("EVENT_VALUE", f"prop event value {v!r}: verb must be one of {', '.join(VERBS)}")
    out = {"verb": verb}
    if verb == "hold":
        bits = rest.split(":")
        if len(bits) not in (2, 3) or not all(bits):
            raise StoryPipeError("EVENT_VALUE", f"prop hold needs hold:<actor>:<anchor>[:<grip>], got {v!r}")
        out.update(actor=bits[0], anchor=bits[1])
        if len(bits) == 3:  # (0.7) named grip point of the prop (library props.<id>.views.<view>.grips)
            out["grip"] = bits[2]
    elif verb in ("throw", "place") and rest:
        try:
            x, y = (float(t) for t in rest.split(","))
        except ValueError:
            raise StoryPipeError("EVENT_VALUE", f"prop {verb} offset must be <x>,<y>, got {v!r}") from None
        out.update(x=x, y=y)
    elif verb == "place":
        raise StoryPipeError("EVENT_VALUE", "prop place needs place:<x>,<y>")
    return out


def prop_states(tl: dict, plan: dict, sh: dict, f: int, actor_row) -> dict:
    """State of every block prop of shot sh at frame f. actor_row(actor_id, frame) -> that actor's body row (for
    recomputing a holder's hand position at a past transition frame)."""
    tween = int((plan.get("director") or {}).get("prop_tween_frames", 3))
    block_shots = {s["shot_id"] for s in plan.get("shots", []) if s.get("block_id") == sh.get("block_id")} or {sh["shot_id"]}
    # (0.4.2) prop state carries across the shots of one block: a prop taken off in shot 1 stays in the hand in shot 2
    evs = sorted([e for e in tl.get("events", []) if e["shot_id"] in block_shots and e["channel"] == "prop"],
                 key=lambda e: (e["start_frame"], e.get("index", 0)))
    shot_start = next(s["start_frame"] for s in tl["shots"] if s["shot_id"] == sh["shot_id"])
    out = {}
    for p in sh.get("props", []):
        pid = p.get("prop_id") or p["requested"]
        mine = [e for e in evs if e["target"] == pid]

        def state_at(F, upto, _p=p, _mine=mine, pid=pid):
            """state at frame F considering events with start_frame <= upto (recursion for transition origins)."""
            st = {"mode": "held", "actor": _p["held_by"]["actor"], "anchor": _p["held_by"]["anchor"],
                  **({"grip": _p["held_by"]["grip"]} if _p["held_by"].get("grip") else {})} if _p.get("held_by") else {"mode": "layout"}
            for e in _mine:
                if e["start_frame"] > min(F, upto):
                    break
                v = parse_value(e["value"])
                t0 = e["start_frame"]
                origin = lambda: freeze(state_at(t0, t0 - 1), t0)
                verb = v["verb"]
                if verb == "hold":
                    st = {"mode": "held", "actor": v["actor"], "anchor": v["anchor"], **({"grip": v["grip"]} if v.get("grip") else {})}
                    if F - t0 < tween:
                        o = origin()
                        # (0.5.1) a hidden prop has no on-screen origin: it appears in the hand (no flight from the layout spot)
                        if o.get("mode") != "hidden":
                            st["tween"] = {"from": o, "w": round((F - t0 + 1) / (tween + 1), 4)}
                elif verb in ("release", "throw", "drop", "place"):
                    o = origin()
                    if o.get("mode") == "hidden":
                        raise StoryPipeError("PROP_STATE", f"{sh['shot_id']}: prop {pid} is hidden at frame {t0}; "
                                             f"{verb} needs an on-screen origin (show or hold it first)", stage="compose")
                    st = {"mode": "free", "from": o} if verb == "release" else \
                        {"mode": verb, "from": o, "t": F - t0, "dur": max(1, e["end_frame"] - t0)}
                    if "x" in v:
                        st["x"], st["y"] = v["x"], v["y"]
                elif verb == "hide":
                    st = {"mode": "hidden"}
                elif verb == "show":
                    st = {"mode": "layout"}
                    layout = _p.get("layout", {})
                    if layout.get("space") == "screen" or layout.get("attach") == "screen":
                        st["shown_at"] = t0
            return st

        def freeze(st, F):
            """attach the holder's body row at frame F so compose can recompute the exact position later."""
            st = dict(st)
            if st.get("mode") == "held":
                st["row"] = actor_row(st["actor"], F)
                st.pop("tween", None)
            return st
        st = state_at(f, f)
        if st != {"mode": "layout"}:
            out[pid] = st
    return out
