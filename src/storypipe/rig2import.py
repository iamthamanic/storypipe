"""(0.8.1) Map katulu.rig2.rig.v0 (+ part SVGs) into the native StoryPipe library contract.

Does NOT invent a parallel episode format. Output is a StoryPipe library/ tree (manifest + SVG bases with named
groups) that the existing compose / timeline / animqa path consumes. Private series art stays outside the public
engine git; call this against a series checkout and write into that series' library/.

Import rules (review corrections):
- Exact anatomical part files only for base geometry — never insert a full-leg drawing as thigh/shin/foot,
  never insert a full head as jaw, never insert variants (head_easy_wide, leg_flex*) as simultaneous base.
- Shared L/R arm drawings register under the side id; the opposite side gets a mirror wrapper when art is shared.
- Missing parts are listed explicitly; empty eye/viseme SVGs are NOT registered as production assets.
- Incomplete candidates may import for diagnosis but status stays ``candidate`` with ``production_blockers``.
"""
from __future__ import annotations

import json
import re
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from defusedxml import ElementTree as DET
from defusedxml.common import DefusedXmlException

from .errors import StoryPipeError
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
# Anatomical draw order (back → front). Variants / flex drawings are NOT base layers.
DEFAULT_LAYER = [
    "coat_skirt_back", "thigh_l", "shin_l", "foot_l", "thigh_r", "shin_r", "foot_r",
    "upper_arm_l", "chest", "neck", "head", "jaw",
    "coat_skirt_front_l", "coat_skirt_front_r",
    "upper_arm_r", "fore_arm_r", "hand_r", "fore_arm_l", "hand_l", "earring",
]
# Stems that must never be auto-added to the base layer from a directory listing.
VARIANT_STEMS = re.compile(
    r"^(head_easy|mouth_easy|leg_flex|arm_pointcam|coat_skirt_front_seated|collar_back|"
    r".*_flex\d+|_wide|_impact|_smear)"
)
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
# Shared L/R art: stem without side → register as that side; mirror opposite when only one file exists.
SHARED_SIDE_STEMS = {
    "upper_arm_r": "upper_arm", "upper_arm_l": "upper_arm",
    "fore_arm_r": "fore_arm", "fore_arm_l": "fore_arm",
    "hand_r": "hand", "hand_l": "hand",
}
LEG_PARTS = {"thigh_r", "thigh_l", "shin_r", "shin_l", "foot_r", "foot_l"}


def load_rig2(path: Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema") != RIG2_SCHEMA:
        raise StoryPipeError("IMPORT_FORMAT", f"expected schema {RIG2_SCHEMA}, got {doc.get('schema')!r}")
    return doc


def _safe_rel(rig_dir: Path, rel: str) -> Path | None:
    """Resolve rel under rig_dir; reject path escape."""
    rig_dir = Path(rig_dir).resolve()
    p = (rig_dir / rel).resolve()
    try:
        p.relative_to(rig_dir)
    except ValueError:
        return None
    return p if p.is_file() else None


def _rewrite_ids(markup: str, prefix: str) -> str:
    """Make nested SVG ids unique under the part group (id=\"x\" → id=\"{prefix}__x\")."""
    def repl(m):
        return f'{m.group(1)}="{prefix}__{m.group(2)}"'
    return re.sub(r'\b(id)=\"([^\"]+)\"', repl, markup)


def _inner_markup(svg_path: Path, id_prefix: str | None = None) -> str:
    try:
        root = DET.parse(svg_path).getroot()
    except (ET.ParseError, DefusedXmlException) as e:
        raise StoryPipeError("UNSAFE_SVG", f"{svg_path.name}: XML parse error {e}")
    parts = []
    for c in list(root):
        parts.append(ET.tostring(c, encoding="unicode"))
    body = "".join(parts)
    if id_prefix:
        body = _rewrite_ids(body, id_prefix)
    return body


def _part_aliases(part: str) -> list[str]:
    """Exact part stem first; shared L/R arm/hand stems without side. Never alias legs→full flex or jaw→head."""
    aliases = [part]
    shared = SHARED_SIDE_STEMS.get(part)
    if shared:
        aliases.append(shared)
    return aliases


def _part_file(rig_dir: Path, view: str, part: str, files: list[str], outfit: str | None = None) -> tuple[Path | None, bool]:
    """Return (path, mirrored). mirrored=True when left side reuses right/shared art (or vice versa via stem)."""
    stems = _part_aliases(part)
    candidates = []
    for stem in stems:
        candidates.append(f"{view}/{stem}.svg")
        if outfit:
            candidates.append(f"{outfit}/{view}/{stem}.svg")
        for od in ("labcoat", "turtleneck", "jacket", "outfits/labcoat", "outfits/turtleneck", "outfits/jacket"):
            candidates.append(f"{od}/{view}/{stem}.svg")
    for rel in candidates:
        p = _safe_rel(rig_dir, rel)
        if p is not None:
            mirrored = part.endswith("_l") and p.stem in ("upper_arm", "fore_arm", "hand",
                                                           "upper_arm_r", "fore_arm_r", "hand_r")
            return p, mirrored
    for f in files:
        for stem in stems:
            if f.endswith(f"/{view}/{stem}.svg") or f == f"{view}/{stem}.svg":
                p = _safe_rel(rig_dir, f)
                if p is not None:
                    mirrored = part.endswith("_l") and p.stem in ("upper_arm", "fore_arm", "hand",
                                                                   "upper_arm_r", "fore_arm_r", "hand_r")
                    return p, mirrored
    return None, False


def _svg_nonempty(path: Path) -> bool:
    """True if the SVG has drawable content (not an empty placeholder)."""
    try:
        root = DET.parse(path).getroot()
    except (ET.ParseError, DefusedXmlException):
        return False
    for e in root.iter():
        tag = e.tag.split("}")[-1]
        if tag in ("path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "image", "use", "text"):
            return True
        if tag == "g" and list(e):
            # nested content checked by iter
            continue
    return False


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


def import_rig2_library(rig2_json: Path, *, rig_id: str = "katulu_rig2", out_library: Path,
                        species: str = "human", fang_count: int = 2) -> dict:
    """Write native library entries for one rig2 package. Returns import_report (deterministic)."""
    doc = load_rig2(rig2_json)
    rig_dir = Path(rig2_json).parent.resolve()
    out_library = Path(out_library)
    files = sorted(doc.get("files") or [])
    if not files:
        files = sorted(str(p.relative_to(rig_dir)) for p in rig_dir.rglob("*.svg"))
    canvas = doc.get("canvas") or [300, 460]
    ground_y = float(doc.get("ground_y") or 434)
    views = [VIEW_MAP.get(v, v) for v in (doc.get("views") or list(VIEW_MAP))]
    for d in sorted(rig_dir.iterdir(), key=lambda p: p.name):
        if d.is_dir() and d.name in VIEW_MAP and VIEW_MAP[d.name] not in views:
            views.append(VIEW_MAP[d.name])
    sk = skeleton_from_rig2(doc)
    angles = {}
    report = {"schema": "storypipe.rig2_import_report/1.0", "source_schema": doc["schema"],
              "source_version": doc.get("version"), "rig_id": rig_id, "views": [], "missing_parts": {},
              "inserted_parts": {}, "production_blockers": [], "source_sha256": sha_json(doc)}
    layer = list(DEFAULT_LAYER)
    # Only add non-variant anatomical stems that are already in DEFAULT_LAYER semantics
    front_parts = sorted({Path(f).stem for f in files if f.startswith("front/") and f.endswith(".svg")})
    for p in front_parts:
        if p in layer or VARIANT_STEMS.match(p) or p.startswith("leg_flex") or p.startswith("head_easy"):
            continue
        if p in JOINT_TO_PART.values() or p in ("chest", "neck", "head", "jaw", "earring"):
            layer.append(p)
    blockers = []
    for view in views:
        src_view = next((k for k, v in VIEW_MAP.items() if v == view), view)
        outfit = doc.get("outfit") or "labcoat"
        try:
            svg, missing, inserted = compose_base_svg(rig_dir, src_view, layer, files, canvas=tuple(canvas), outfit=outfit)
        except StoryPipeError as e:
            report["views"].append({"view": view, "error": str(e)})
            blockers.append(f"{view}: {e}")
            continue
        report["missing_parts"][view] = missing
        report["inserted_parts"][view] = inserted
        if missing:
            blockers.append(f"{view}: missing parts {missing}")
        base_rel = f"rigs/{rig_id}/{view}/base.svg"
        base_path = out_library / base_rel
        base_path.parent.mkdir(parents=True, exist_ok=True)
        base_path.write_text(svg, encoding="utf-8")
        a = {"base": base_rel, "eyes": {}, "mouths": {}, "head_box": [60, 20, 240, 180]}
        for e in ("neutral", "blink"):
            cand = _safe_rel(rig_dir, f"{src_view}/eyes_{e}.svg")
            if cand and _svg_nonempty(cand):
                rel = f"rigs/{rig_id}/{view}/eyes_{e}.svg"
                shutil.copyfile(cand, out_library / rel)
                a["eyes"][e] = rel
        for v in "XABCDEFGH":
            cand = _safe_rel(rig_dir, f"{src_view}/mouth/mouth_{v}.svg") or _safe_rel(rig_dir, f"{src_view}/mouth_{v}.svg")
            if cand and _svg_nonempty(cand):
                rel = f"rigs/{rig_id}/{view}/mouth_{v}.svg"
                shutil.copyfile(cand, out_library / rel)
                a["mouths"][v] = rel
        if not a["eyes"]:
            blockers.append(f"{view}: no non-empty eyes (not registering empty placeholders)")
        if not a["mouths"]:
            blockers.append(f"{view}: no non-empty mouths/visemes (not registering empty placeholders)")
        angles[view] = a
        report["views"].append({"view": view, "base": base_rel, "ok": True, "missing": missing,
                                "parts": [x["part"] for x in inserted]})
    hand_dir = out_library / f"rigs/{rig_id}"
    hand_meta = hands_from_rig2(doc, rig_dir, hand_dir)
    hands = {}
    for name in hand_meta["glyphs"]:
        src = None
        for folder in (rig_dir / "hands_v27", rig_dir / "hands"):
            if (folder / f"{name}.svg").is_file() and _svg_nonempty(folder / f"{name}.svg"):
                src = folder / f"{name}.svg"
                break
        if src:
            rel = f"rigs/{rig_id}/hand_{name}.svg"
            shutil.copyfile(src, out_library / rel)
            hands[name] = rel
    man_path = out_library / "manifest.json"
    if man_path.is_file():
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    else:
        manifest = {"schema_version": "1.0", "library_id": out_library.name, "rigs": {}, "props": {},
                    "backgrounds": {}, "effects": {}}
    combos = {}
    for body in angles:
        combos[body] = [h for h in angles if h != "back" or body == "back"]
    # Incomplete packages stay candidate — never auto-approved.
    status = doc.get("status") or "candidate"
    if status == "approved" and blockers:
        status = "candidate"
        blockers.append("status demoted from approved: production blockers present")
    report["production_blockers"] = sorted(set(blockers))
    manifest.setdefault("rigs", {})[rig_id] = {
        "species": species, "fang_count": fang_count, "canvas": [0, 0, *canvas], "ground": [canvas[0] / 2, ground_y],
        "angles": angles, "skeleton": sk, "hands": hands, "poses": {"neutral": {}},
        "view_combinations": combos,
        "status": status,
        "rig2_version": doc.get("version"),
        "grip_anchors_local": hand_meta.get("grip_anchors_local") or {},
        "anchors": _hand_anchors(angles),
        "production_blockers": report["production_blockers"],
    }
    seat = (doc.get("s3_seat") or {}).get("seat_surface") or (doc.get("seat_surface") or {}).get("front", {}).get("seat_surface")
    if seat:
        report["seat_surface"] = seat
    man_path.parent.mkdir(parents=True, exist_ok=True)
    man_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["manifest"] = str(man_path)
    report["joint_count"] = len(sk.get("joints") or {})
    report["ik_chains"] = sorted((sk.get("ik_chains") or {}))
    report["status"] = status
    report["final_ready"] = False if report["production_blockers"] or status != "approved" else True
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
    rid = rig_id or "katulu_rig2"
    report = import_rig2_library(source, rig_id=rid, out_library=out_library)
    notes = [f"imported {rid} v{doc.get('version')} → {out_library}",
             f"views ok: {sum(1 for v in report['views'] if v.get('ok'))}/{len(report['views'])}",
             f"joints: {report['joint_count']}, ik_chains: {report['ik_chains']}",
             f"status={report.get('status')} final_ready={report.get('final_ready')}",
             f"blockers: {len(report.get('production_blockers') or [])}"]
    return report, notes
