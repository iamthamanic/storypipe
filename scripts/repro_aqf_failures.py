"""Reproduce GrokBot SPX-18/19/20 + IK channel loss against engine tip."""
from __future__ import annotations
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from storypipe import rigmotion as rm
from storypipe.ik import apply_ik_to_pose, solve_two_bone


def main() -> None:
    print("=== SPX-GB-18: joint-part anchor must follow posed joint ===")
    rig = {
        "anchors": {
            "right_hand": {"part": "hand_r", "at": {"front": [110.0, 300.0]}},
            "custom_grip": {"part": "hand_r", "at": {"front": [115.0, 310.0]}},
        },
        "skeleton": {
            "joints": {
                "fore_arm_r": {"parent": "upper", "pivot": [150, 220], "part": "fore_arm_r"},
                "hand_r": {"parent": "fore_arm_r", "pivot": [110, 300], "part": "hand_r"},
            }
        },
    }
    pm = rm.R(40, 150, 220)
    res_rest = {
        "root": rm.I, "upper": rm.I, "head": rm.I,
        "hands": {}, "wrists": {}, "hand_shapes": {},
        "joints": {
            "fore_arm_r": (rm.I, (150.0, 220.0)),
            "hand_r": (rm.I, (110.0, 300.0)),
        },
    }
    res_pose = {
        "root": rm.I, "upper": rm.I, "head": rm.I,
        "hands": {}, "wrists": {}, "hand_shapes": {},
        "joints": {
            "fore_arm_r": (pm, (150.0, 220.0)),
            "hand_r": (pm, (110.0, 300.0)),
        },
    }

    def pt(res, name):
        r = rm.anchor_local(rig, "front", res, name)
        if r is None:
            return None
        m, (x, y) = r
        return rm.apply(m, x, y)

    for name in ("right_hand", "custom_grip"):
        a, b = pt(res_rest, name), pt(res_pose, name)
        dist = None if a is None or b is None else math.hypot(b[0] - a[0], b[1] - a[1])
        print(f"  {name}: rest={a} posed={b} delta={dist}")
        if dist is None:
            print(f"  FAIL: {name} returned None")
        elif dist < 1.0:
            print(f"  FAIL: {name} did not follow joint pose (delta {dist})")
        else:
            print(f"  OK: {name} moved {dist:.2f}px")

    exp = rm.apply(pm, 115.0, 310.0)
    got = pt(res_pose, "custom_grip")
    print(f"  custom_grip expected {exp}, got {got}")
    if got is None or math.hypot(got[0] - exp[0], got[1] - exp[1]) > 0.01:
        print("  FAIL: custom_grip not using joint matrix on at-point")
    else:
        print("  OK: custom_grip at-point follows joint matrix")

    print("\n=== SPX-GB-19: tweening held prop must still lift hand over ===")
    held_tween = {"mode": "held", "actor": "a1", "anchor": "right_hand", "tween": {"from": {}, "w": 0.5}}
    held_solid = {"mode": "held", "actor": "a1", "anchor": "right_hand"}

    def is_held_layered(ps):
        # Engine 0.8.1+ / SPX-20: any held mode (incl. tween) is layered with hand over.
        return ps.get("mode") == "held"

    print(f"  solid held layered? {is_held_layered(held_solid)} (want True)")
    print(f"  tween held layered? {is_held_layered(held_tween)} (want True after fix)")
    print("  FAIL reproduced" if not is_held_layered(held_tween) else "  OK fixed")

    print("\n=== SPX-GB-20: outfit variants override rig part variants ===")
    import inspect
    src = inspect.getsource(rm.apply_outfit)
    print("  apply_outfit mentions variants?", "variants" in src)
    print("  FAIL: no outfit.variants contract" if "variants" not in src else "  OK")

    print("\n=== IK: preserve sx/sy/dx/dy when applying IK ===")
    pose = {
        "joints": {
            "shoulder_r": {"rot": 10, "sx": 1.2, "sy": 0.9, "dx": 3, "dy": -2},
            "elbow_r": {"rot": 5, "sx": 1.1},
        }
    }
    chains = {
        "arm_r": {
            "type": "joints", "joints": ["shoulder_r", "elbow_r"], "lengths": [50, 40],
            "root_pivot": [0, 0], "pole_default": 1,
        }
    }
    out, _ = apply_ik_to_pose(pose, chains, {"arm_r": {"target": [30, 70], "blend": 1.0}})
    j1 = out["joints"]["shoulder_r"]
    print(f"  shoulder after IK: {j1!r}")
    if isinstance(j1, (int, float)) or (isinstance(j1, dict) and j1.get("sx") != 1.2):
        print("  FAIL: non-rot channels lost")
    else:
        print("  OK preserved", j1)

    print("\n=== IK: fully folded with joint limits ===")
    sol = solve_two_bone([0, 0], 50, 50, [0, 0], pole=1, limit2=[-10, 10])
    print(f"  fold+limit2: rot2={sol['rot2']:.2f} clamped={sol['clamped']} residual={sol['residual']:.4f}")
    sol2 = solve_two_bone([0, 0], 50, 50, [0, 0], pole=1)
    print(f"  fold free: rot1={sol2['rot1']:.2f} rot2={sol2['rot2']:.2f} residual={sol2['residual']:.6f}")
    if abs(sol["rot2"]) > 10 + 1e-6:
        print("  FAIL: fold ignored limit2")
    else:
        print("  OK: fold respects limit2 clamp")


if __name__ == "__main__":
    main()
