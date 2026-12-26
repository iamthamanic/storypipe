"""Rig2 base SVG composition, skeleton, and hand anchor extraction."""
from __future__ import annotations

import shutil
from ..errors import StoryPipeError
from .schema import JOINT_TO_PART, LEG_PARTS, PIVOT_KEY, VARIANT_STEMS, VIEW_MAP, _inner_markup, _part_file, _safe_rel, _svg_nonempty
from pathlib import Path


def compose_base_svg(rig_dir: Path, view: str, parts_order: list[str], files: list[str], canvas=(300, 460),
                     outfit: str | None = "labcoat") -> tuple[str, list[str], list[dict]]:
    """Wrap each available anatomical part SVG in <g id=\"part\">. Returns (svg, missing, inserted)."""
    body = []
    missing = []
    inserted = []
    seen_sources: dict[str, str] = {}  # abspath → first part that claimed it (detect triple-insert)
    for part in parts_order:
        if VARIANT_STEMS.match(part) or part.startswith("leg_flex") or part.startswith("head_easy"):
            continue
        if part == "jaw":
            # Only a dedicated jaw.svg — never fall back to head (would duplicate the head drawing).
            pf = _safe_rel(rig_dir, f"{view}/jaw.svg")
            if pf is None and outfit:
                pf = _safe_rel(rig_dir, f"{outfit}/{view}/jaw.svg")
            if pf is None:
                missing.append(part)
                continue
            body.append(f'<g id="{part}">{_inner_markup(pf, part)}</g>')
            inserted.append({"part": part, "file": str(pf.relative_to(Path(rig_dir).resolve())), "mirrored": False})
            continue
        if part in LEG_PARTS:
            # Require a dedicated thigh/shin/foot file — never reuse leg_flex* as all three.
            exact = _safe_rel(rig_dir, f"{view}/{part}.svg")
            if exact is None:
                missing.append(part)
                continue
            key = str(exact.resolve())
            if key in seen_sources:
                missing.append(f"{part}(blocked: same file as {seen_sources[key]})")
                continue
            seen_sources[key] = part
            body.append(f'<g id="{part}">{_inner_markup(exact, part)}</g>')
            inserted.append({"part": part, "file": str(exact.relative_to(Path(rig_dir).resolve())), "mirrored": False})
            continue
        pf, mirrored = _part_file(rig_dir, view, part, files, outfit=outfit)
        if pf is None:
            missing.append(part)
            continue
        key = str(pf.resolve())
        # Shared stem may be used once per side (upper_arm_r and upper_arm_l both OK from upper_arm.svg).
        inner = _inner_markup(pf, part)
        if mirrored:
            # Side registration: mirror about canvas centre x so left reuses right/shared art.
            cx = canvas[0] / 2.0
            inner = f'<g transform="translate({cx} 0) scale(-1 1) translate({-cx} 0)">{inner}</g>'
        body.append(f'<g id="{part}">{inner}</g>')
        inserted.append({"part": part, "file": str(pf.relative_to(Path(rig_dir).resolve())),
                         "mirrored": mirrored, "shared_stem": pf.stem != part})
    # Optional single full-leg drawing once (never thrice as thigh/shin/foot).
    if any(p in missing for p in LEG_PARTS):
        for stem in ("legs", "leg_flex0_knee0"):
            cands = [f"{view}/{stem}.svg"]
            if outfit:
                cands.append(f"{outfit}/{view}/{stem}.svg")
            for od in ("labcoat", "turtleneck", "jacket"):
                cands.append(f"{od}/{view}/{stem}.svg")
            lf = next((p for rel in cands if (p := _safe_rel(rig_dir, rel)) is not None), None)
            if lf is not None:
                body.insert(0, f'<g id="legs">{_inner_markup(lf, "legs")}</g>')
                inserted.insert(0, {"part": "legs", "file": str(lf.relative_to(Path(rig_dir).resolve())),
                                    "mirrored": False, "note": "single full-leg fallback; anatomical thigh/shin/foot still missing"})
                break
    if not body:
        raise StoryPipeError("RIG2_EMPTY_VIEW", f"{view}: no part SVGs found under {rig_dir}")
    note = f"<!-- rig2import missing parts: {','.join(missing)} -->" if missing else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas[0]} {canvas[1]}">'
           f"{note}{''.join(body)}</svg>")
    return svg, missing, inserted


def skeleton_from_rig2(doc: dict) -> dict:
    """Native skeleton.joints + ik_chains + necks from rig2 pivots_R / joints / segment_lengths_true."""
    pivots = doc.get("pivots_R") or {}
    joints_src = doc.get("joints") or {}
    joints = {}
    for name, jd in joints_src.items():
        if name == "root" and jd.get("parent") is None:
            continue
        part = JOINT_TO_PART.get(name, name)
        parent = jd.get("parent")
        if parent in (None, "root"):
            parent = "upper"
        elif parent == "chest":
            parent = "upper" if name.startswith(("upper_arm", "neck")) else parent
        if name == "chest":
            parent = "root"
        pv = {}
        key = PIVOT_KEY.get(name)
        for view, table in pivots.items():
            nv = VIEW_MAP.get(view, view)
            if key and key in table:
                pv[nv] = list(table[key])
            elif f"J_{name}" in table:
                pv[nv] = list(table[f"J_{name}"])
        entry = {"part": part, "parent": parent if parent != "chest" else "upper"}
        if name == "chest":
            entry["parent"] = "root"
        if name == "neck":
            entry["parent"] = "upper"
        if name == "head":
            entry["parent"] = "neck" if "neck" in joints_src else "upper"
        if pv:
            entry["pivot"] = pv if len(pv) > 1 else next(iter(pv.values()))
        if name == "earring":
            entry["secondary"] = {"driver": "head", "gain": 1.0, "delay": 2, "decay": 3.0, "max_deg": 8}
        if "skirt" in name or name.startswith("coat_skirt"):
            entry["secondary"] = {"driver": "torso", "gain": 0.8, "delay": 2, "decay": 4.0, "max_deg": 12}
        joints[name] = entry
    if doc.get("jaw_profile"):
        hinge = doc["jaw_profile"].get("hinge") or [156, 118]
        joints["jaw"] = {"part": "jaw", "parent": "head", "pivot": {"profile_left": list(hinge), "*": list(hinge)}}
    seglen = doc.get("segment_lengths_true") or {}
    ik = {}
    if seglen.get("upper_arm") and seglen.get("fore_arm"):
        for side, j1, j2, pk in (("r", "upper_arm_r", "fore_arm_r", "J03_shoulder_r"),
                                 ("l", "upper_arm_l", "fore_arm_l", "J03_shoulder_l")):
            if j1 in joints and j2 in joints:
                root_pv = {VIEW_MAP.get(v, v): list(t[pk]) for v, t in pivots.items() if pk in t}
                ik[f"arm_{side}"] = {"type": "joints", "joints": [j1, j2],
                                     "lengths": [float(seglen["upper_arm"]), float(seglen["fore_arm"])],
                                     "root_pivot": root_pv or [150, 200], "pole_default": 1 if side == "r" else -1,
                                     "limits": {"parent": [-160, 160], "child": [0, 145]}}
    if seglen.get("thigh") and seglen.get("shin"):
        for side, j1, j2, pk in (("r", "thigh_r", "shin_r", "J08_hip_r"), ("l", "thigh_l", "shin_l", "J08_hip_l")):
            if j1 in joints and j2 in joints:
                root_pv = {VIEW_MAP.get(v, v): list(t[pk]) for v, t in pivots.items() if pk in t}
                ik[f"leg_{side}"] = {"type": "joints", "joints": [j1, j2],
                                     "lengths": [float(seglen["thigh"]), float(seglen["shin"])],
                                     "root_pivot": root_pv or [150, 280], "pole_default": 1,
                                     "limits": {"parent": [-40, 90], "child": [0, 140]}}
    necks = {}
    for view, table in pivots.items():
        nv = VIEW_MAP.get(view, view)
        if "J02_neck_base" in table:
            necks[nv] = list(table["J02_neck_base"])
    hip = None
    for view, table in pivots.items():
        if "J07_root" in table:
            hip = list(table["J07_root"])
            break
    sk = {"hip": hip or [150, 278], "neck": necks.get("front") or [150, 180], "head": "head",
          "upper_body": ["chest", "torso"], "joints": joints, "necks": necks}
    if ik:
        sk["ik_chains"] = ik
    lv = doc.get("leg_variants")
    if isinstance(lv, dict):
        bend = {part: rows for part, rows in lv.items() if isinstance(rows, list)}
        if bend:
            sk["bend_drawings"] = bend
    return sk



def _hand_anchors(angles: dict) -> dict:
    """Legacy anchors entry so hold:…:right_hand validates without limbs; joint IK still drives pose."""
    views = list(angles.keys())
    at = {v: [0, 0] for v in views}
    out = {}
    for name, part in (("hand_r", "hand_r"), ("hand_l", "hand_l"), ("right_hand", "hand_r"), ("left_hand", "hand_l")):
        out[name] = {"part": part, "at": dict(at)}
    return out

def hands_from_rig2(doc: dict, rig_dir: Path, out_hands: Path) -> dict:
    """Copy hand glyphs; attach grip_center / grip_axis / diameter metadata (assets only — no engine geometry)."""
    out_hands.mkdir(parents=True, exist_ok=True)
    hands = {}
    src = rig_dir / "hands"
    src27 = rig_dir / "hands_v27"
    for folder in (src27, src):
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("*.svg")):
            if not _svg_nonempty(f):
                continue
            name = f.stem
            dst = out_hands / f"{name}.svg"
            shutil.copyfile(f, dst)
            hands[name] = f"rigs/{{rig}}/hand_{name}.svg"
    anchors = (doc.get("hands") or {}).get("grip_anchors_local") or {}
    return {"glyphs": sorted(hands), "grip_anchors_local": anchors}
