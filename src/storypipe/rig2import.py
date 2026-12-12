"""(0.8.1) Map katulu.rig2.rig.v0 (+ part SVGs) into the native StoryPipe library contract.

Does NOT invent a parallel episode format. Output is a StoryPipe library/ tree (manifest + SVG bases with named
groups) that the existing compose / timeline / animqa path consumes. Private series art stays outside the public
engine git; call this against a series checkout and write into that series' library/.
"""
from __future__ import annotations

import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from .errors import StoryPipeError
from .svgsafe import tag
from .util import sha_json

RIG2_SCHEMA = "katulu.rig2.rig.v0"
VIEW_MAP = {
    "front": "front",
    "three_quarter_right": "three_quarter_right",
    "three_quarter_left": "three_quarter_left",
    "profile_left": "profile_left",
    "profile_right": "profile_right",
    "back": "back",
    "back_three_quarter_right": "back_three_quarter_right",
    "back_three_quarter_left": "back_three_quarter_left",
}
# Default draw order (back → front) when composing a base from absolute-positioned part SVGs.
DEFAULT_LAYER = [
    "coat_skirt_back", "thigh_l", "shin_l", "foot_l", "thigh_r", "shin_r", "foot_r",
    "upper_arm_l", "chest", "neck", "head", "jaw",
    "coat_skirt_front_l", "coat_skirt_front_r",
    "upper_arm_r", "fore_arm_r", "hand_r", "fore_arm_l", "hand_l", "earring",
]
JOINT_TO_PART = {
    "root": "root", "chest": "chest", "neck": "neck", "head": "head",
    "upper_arm_r": "upper_arm_r", "fore_arm_r": "fore_arm_r", "hand_r": "hand_r",
    "upper_arm_l": "upper_arm_l", "fore_arm_l": "fore_arm_l", "hand_l": "hand_l",
    "thigh_r": "thigh_r", "shin_r": "shin_r", "foot_r": "foot_r",
    "thigh_l": "thigh_l", "shin_l": "shin_l", "foot_l": "foot_l",
    "coat_skirt_front_r": "coat_skirt_front_r", "coat_skirt_front_l": "coat_skirt_front_l",
    "coat_skirt_back": "coat_skirt_back", "earring": "earring", "jaw": "jaw",
}
PIVOT_KEY = {
    "head": "J01_head", "neck": "J02_neck_base",
    "upper_arm_r": "J03_shoulder_r", "upper_arm_l": "J03_shoulder_l",
    "fore_arm_r": "J04_elbow_r", "fore_arm_l": "J04_elbow_l",
    "hand_r": "J05_wrist_r", "hand_l": "J05_wrist_l",
    "root": "J07_root",
    "thigh_r": "J08_hip_r", "thigh_l": "J08_hip_l",
    "shin_r": "J09_knee_r", "shin_l": "J09_knee_l",
    "foot_r": "J10_ankle_r", "foot_l": "J10_ankle_l",
    "earring": "J14_earring",
}


def load_rig2(path: Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != RIG2_SCHEMA:
        raise StoryPipeError("IMPORT_FORMAT", f"expected schema {RIG2_SCHEMA}, got {doc.get('schema')!r}")
    return doc


def _inner_markup(svg_path: Path) -> str:
    root = ET.parse(svg_path).getroot()
    parts = []
    for c in list(root):
        parts.append(ET.tostring(c, encoding="unicode"))
    return "".join(parts)


def _part_aliases(part: str) -> list[str]:
    """Map StoryPipe joint part ids to rig2 filename stems (shared L/R art, legs as flex variants)."""
    aliases = [part]
    for side in ("_r", "_l"):
        if part.endswith(side):
            aliases.append(part[: -len(side)])  # upper_arm_r → upper_arm
    if part.startswith("thigh") or part.startswith("shin") or part.startswith("foot") or part.startswith("leg"):
        aliases += ["leg_flex0_knee0", "legs"]
    if part == "jaw":
        aliases += ["head"]  # jaw may be cut into head until a separate jaw SVG exists
    return aliases


def _part_file(rig_dir: Path, view: str, part: str, files: list[str], outfit: str | None = None) -> Path | None:
    stems = _part_aliases(part)
    candidates = []
    for stem in stems:
        candidates.append(f"{view}/{stem}.svg")
        if outfit:
            candidates.append(f"{outfit}/{view}/{stem}.svg")
        # search any outfit folder
        for od in ("labcoat", "turtleneck", "jacket", "outfits/labcoat", "outfits/turtleneck", "outfits/jacket"):
            candidates.append(f"{od}/{view}/{stem}.svg")
    for rel in candidates:
        p = rig_dir / rel
        if p.is_file():
            return p
    for f in files:
        for stem in stems:
            if f.endswith(f"/{view}/{stem}.svg") or f == f"{view}/{stem}.svg":
                p = rig_dir / f
                if p.is_file():
                    return p
    return None


def compose_base_svg(rig_dir: Path, view: str, parts_order: list[str], files: list[str], canvas=(300, 460),
                     outfit: str | None = "labcoat") -> str:
    """Wrap each available part SVG in <g id="part"> so StoryPipe joint/part transforms can find them."""
    body = []
    missing = []
    for part in parts_order:
        pf = _part_file(rig_dir, view, part, files, outfit=outfit)
        if pf is None:
            missing.append(part)
            continue
        body.append(f'<g id="{part}">{_inner_markup(pf)}</g>')
    # Always include a torso/legs fallback group so non-joint compose still has something
    if not body:
        raise StoryPipeError("RIG2_EMPTY_VIEW", f"{view}: no part SVGs found under {rig_dir}")
    note = f"<!-- rig2import missing parts: {','.join(missing)} -->" if missing else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas[0]} {canvas[1]}">'
            f"{note}{''.join(body)}</svg>")


def skeleton_from_rig2(doc: dict) -> dict:
    """Native skeleton.joints + ik_chains + necks from rig2 pivots_R / joints / segment_lengths_true."""
    pivots = doc.get("pivots_R") or {}
    joints_src = doc.get("joints") or {}
    joints = {}
    for name, jd in joints_src.items():
        if name == "root" and jd.get("parent") is None:
            # StoryPipe uses parent root|upper|head|<joint>; root joint is optional — map chest parent to upper
            continue
        part = JOINT_TO_PART.get(name, name)
        parent = jd.get("parent")
        if parent in (None, "root"):
            parent = "upper"
        elif parent == "chest":
            parent = "upper" if name.startswith(("upper_arm", "neck")) else parent
        # chest itself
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
    # jaw (SPX-07a): optional joint under head when jaw_profile present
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
    # bend drawings from leg_variants when authored as {part: [{min_deg,max_deg,variant}, ...]}
    lv = doc.get("leg_variants")
    if isinstance(lv, dict):
        bend = {part: rows for part, rows in lv.items() if isinstance(rows, list)}
        if bend:
            sk["bend_drawings"] = bend
    return sk


def hands_from_rig2(doc: dict, rig_dir: Path, out_hands: Path) -> dict:
    """Copy hand glyphs; attach grip_center / grip_axis / diameter metadata into a side file for the manifest."""
    out_hands.mkdir(parents=True, exist_ok=True)
    hands = {}
    src = rig_dir / "hands"
    src27 = rig_dir / "hands_v27"
    for folder in (src27, src):
        if not folder.is_dir():
            continue
        for f in folder.glob("*.svg"):
            name = f.stem
            dst = out_hands / f"{name}.svg"
            shutil.copyfile(f, dst)
            hands[name] = str(dst.relative_to(out_hands.parent.parent)) if False else f"rigs/{{rig}}/hand_{name}.svg"
    anchors = (doc.get("hands") or {}).get("grip_anchors_local") or {}
    return {"glyphs": sorted(hands), "grip_anchors_local": anchors}


def import_rig2_library(rig2_json: Path, *, rig_id: str = "katulu_rig2", out_library: Path,
                        species: str = "human", fang_count: int = 2) -> dict:
    """Write native library entries for one rig2 package. Returns import_report."""
    doc = load_rig2(rig2_json)
    rig_dir = Path(rig2_json).parent
    out_library = Path(out_library)
    files = list(doc.get("files") or [])
    if not files:
        files = [str(p.relative_to(rig_dir)) for p in rig_dir.rglob("*.svg")]
    canvas = doc.get("canvas") or [300, 460]
    ground_y = float(doc.get("ground_y") or 434)
    views = [VIEW_MAP.get(v, v) for v in (doc.get("views") or list(VIEW_MAP))]
    # Also include views that have folders even if not listed
    for d in rig_dir.iterdir():
        if d.is_dir() and d.name in VIEW_MAP and VIEW_MAP[d.name] not in views:
            views.append(VIEW_MAP[d.name])
    sk = skeleton_from_rig2(doc)
    angles = {}
    report = {"schema": "storypipe.rig2_import_report/1.0", "source_schema": doc["schema"],
              "source_version": doc.get("version"), "rig_id": rig_id, "views": [], "missing_parts": {},
              "source_sha256": sha_json(doc)}
    layer = list(DEFAULT_LAYER)
    # Prefer parts that actually exist for front as layer seed
    front_parts = [Path(f).stem for f in files if f.startswith("front/") and f.endswith(".svg")]
    for p in front_parts:
        if p not in layer:
            layer.append(p)
    for view in views:
        src_view = next((k for k, v in VIEW_MAP.items() if v == view), view)
        outfit = doc.get("outfit") or "labcoat"
        try:
            svg = compose_base_svg(rig_dir, src_view, layer, files, canvas=tuple(canvas), outfit=outfit)
        except StoryPipeError as e:
            report["views"].append({"view": view, "error": str(e)})
            continue
        base_rel = f"rigs/{rig_id}/{view}/base.svg"
        base_path = out_library / base_rel
        base_path.parent.mkdir(parents=True, exist_ok=True)
        base_path.write_text(svg, encoding="utf-8")
        # Minimal eyes/mouth placeholders: copy from series if present, else empty
        a = {"base": base_rel, "eyes": {}, "mouths": {}, "head_box": [60, 20, 240, 180]}
        for e in ("neutral", "blink"):
            cand = rig_dir / src_view / f"eyes_{e}.svg"
            if cand.is_file():
                rel = f"rigs/{rig_id}/{view}/eyes_{e}.svg"
                shutil.copyfile(cand, out_library / rel)
                a["eyes"][e] = rel
        for v in "XABCDEFGH":
            cand = rig_dir / src_view / "mouth" / f"mouth_{v}.svg"
            if not cand.is_file():
                cand = rig_dir / src_view / f"mouth_{v}.svg"
            if cand.is_file():
                rel = f"rigs/{rig_id}/{view}/mouth_{v}.svg"
                shutil.copyfile(cand, out_library / rel)
                a["mouths"][v] = rel
        if not a["eyes"]:
            rel = f"rigs/{rig_id}/{view}/eyes_neutral.svg"
            (out_library / rel).write_text(
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas[0]} {canvas[1]}"></svg>', encoding="utf-8")
            a["eyes"]["neutral"] = rel
        if not a["mouths"]:
            for v in "XABCDEFGH":
                rel = f"rigs/{rig_id}/{view}/mouth_{v}.svg"
                (out_library / rel).write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {canvas[0]} {canvas[1]}"></svg>', encoding="utf-8")
                a["mouths"][v] = rel
        angles[view] = a
        report["views"].append({"view": view, "base": base_rel, "ok": True})
    # Hands
    hand_dir = out_library / f"rigs/{rig_id}"
    hand_meta = hands_from_rig2(doc, rig_dir, hand_dir)
    hands = {}
    for name in hand_meta["glyphs"]:
        src = None
        for folder in (rig_dir / "hands_v27", rig_dir / "hands"):
            if (folder / f"{name}.svg").is_file():
                src = folder / f"{name}.svg"
                break
        if src:
            rel = f"rigs/{rig_id}/hand_{name}.svg"
            shutil.copyfile(src, out_library / rel)
            hands[name] = rel
    # Manifest merge
    man_path = out_library / "manifest.json"
    if man_path.is_file():
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    else:
        manifest = {"schema_version": "1.0", "library_id": out_library.name, "rigs": {}, "props": {},
                    "backgrounds": {}, "effects": {}}
    combos = {}
    for body in angles:
        combos[body] = [h for h in angles if h != "back" or body == "back"]
    manifest.setdefault("rigs", {})[rig_id] = {
        "species": species, "fang_count": fang_count, "canvas": [0, 0, *canvas], "ground": [canvas[0] / 2, ground_y],
        "angles": angles, "skeleton": sk, "hands": hands, "poses": {"neutral": {}},
        "view_combinations": combos,
        "status": doc.get("status") or "candidate",
        "rig2_version": doc.get("version"),
        "grip_anchors_local": hand_meta.get("grip_anchors_local") or {},
    }
    # Seat surface on chair prop if declared
    seat = (doc.get("s3_seat") or {}).get("seat_surface") or (doc.get("seat_surface") or {}).get("front", {}).get("seat_surface")
    if seat:
        report["seat_surface"] = seat
    man_path.parent.mkdir(parents=True, exist_ok=True)
    man_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["manifest"] = str(man_path)
    report["joint_count"] = len(sk.get("joints") or {})
    report["ik_chains"] = sorted((sk.get("ik_chains") or {}))
    return report


def from_katulu_rig2_library(source: Path, out_library: Path, *, rig_id: str | None = None) -> tuple[dict, list[str]]:
    """Importer entry used by CLI. source = path to rig2.json OR a directory containing it."""
    source = Path(source)
    if source.is_dir():
        cand = source / "rig2.json"
        if not cand.is_file():
            raise StoryPipeError("IMPORT_FORMAT", f"no rig2.json in {source}")
        source = cand
    doc = load_rig2(source)
    rid = rig_id or re.sub(r"[^a-z0-9_]+", "_", (doc.get("outfit") and f"katulu_rig2") or "katulu_rig2")
    if not rig_id:
        rid = "katulu_rig2"
    report = import_rig2_library(source, rig_id=rid, out_library=out_library)
    notes = [f"imported {rid} v{doc.get('version')} → {out_library}",
             f"views ok: {sum(1 for v in report['views'] if v.get('ok'))}/{len(report['views'])}",
             f"joints: {report['joint_count']}, ik_chains: {report['ik_chains']}"]
    return report, notes
