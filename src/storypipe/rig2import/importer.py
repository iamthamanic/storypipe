"""Rig2 library import and Katulu convenience entry point."""
from __future__ import annotations

import json
import shutil
from ..errors import StoryPipeError
from ..util import sha_json
from .schema import DEFAULT_LAYER, JOINT_TO_PART, VARIANT_STEMS, VIEW_MAP, _safe_rel, _svg_nonempty, load_rig2
from .skeleton import _hand_anchors, compose_base_svg, hands_from_rig2, skeleton_from_rig2
from pathlib import Path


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
