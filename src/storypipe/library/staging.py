"""Library preview rendering, contact sheets, staging, and manifest patching."""
from __future__ import annotations

import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import StoryPipeError
from ..svgsafe import append_parts, read_svg, sanitize_text, tag
from ..util import inside, load_json, save_json, sha_bytes, sha_file, utc_now
from .checks import _check_wav

PATCHABLE = ("skeleton", "poses", "body_box", "attachments", "outfits", "parts", "cycles", "clips", "anchors", "gaze", "hands", "costumes", "status", "retired_by",
             "mouth_set_for")


def render_preview(lib, aid: str, out_dir: Path, width: int | None = None) -> dict:
    import cairosvg
    e, p = lib.resolve(aid)
    vb = e["viewBox"]
    root = ET.Element(tag("svg"), {"viewBox": " ".join(map(str, vb)), "width": str(vb[2]), "height": str(vb[3])})
    if e["kind"] in ("expression", "mouth"):
        base = lib.file(lib.get(e["compatible_base"])["path"])
        append_parts(root, base, "base")
        append_parts(root, p, "overlay")
    else:
        append_parts(root, p, "asset")
    svg = ET.tostring(root)
    out = Path(out_dir) / f"{sha_bytes(svg)[:24]}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.is_file():
        cairosvg.svg2png(bytestring=svg, write_to=str(out), output_width=width or int(vb[2]))
    return {"asset_id": aid, "version": e["version"], "status": e["status"], "preview": str(out),
            "note": "Draft preview for inspection; not a visual approval."}

def render_contact_sheet(lib, ids: list[str], out: Path, cols=8, cell=180, title="") -> Path:
    """Render several assets (with their base for overlays) into one labelled PNG for agent/human review."""
    from PIL import Image, ImageDraw
    tiles = []
    for aid in ids:
        info = render_preview(lib, aid, out.parent / "_tiles" / out.stem, width=cell)
        im = Image.open(info["preview"]).convert("RGBA")
        im.thumbnail((cell, cell * 2))
        bg = Image.new("RGBA", im.size, "#fbf7ef")
        tiles.append((aid, Image.alpha_composite(bg, im).convert("RGB")))
    rows = (len(tiles) + cols - 1) // cols
    th = max((t.height for _, t in tiles), default=cell) + 30
    sheet = Image.new("RGB", (cols * cell, rows * th + 30), "#efe6d6")
    d = ImageDraw.Draw(sheet)
    d.text((8, 8), title, fill="#302c32")
    for i, (aid, t) in enumerate(tiles):
        x, y = (i % cols) * cell, 30 + (i // cols) * th
        sheet.paste(t, (x + (cell - t.width) // 2, y + 24))
        lab = aid.split("/", 2)[-1]
        d.text((x + 3, y + 4), lab if len(lab) <= cell // 6 else "…" + lab[-(cell // 6 - 1):], fill="#302c32")
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out


def stage_asset(lib, staging_dir: Path, svg_path: Path, kind: str, target_rel: str, entry: dict) -> dict:
    """Copy a candidate SVG (or, for kind 'sfx', a PCM WAV) into staging with a pending manifest patch; it is not usable
    until imported."""
    inside(lib.root, target_rel, "target path")
    if kind == "sfx":  # (0.4)
        _check_wav(Path(svg_path))
        data = Path(svg_path).read_bytes()
        h = sha_bytes(data)
        sd = Path(staging_dir) / h[:16]
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "asset.wav").write_bytes(data)
    else:
        raw = Path(svg_path).read_text(encoding="utf-8")
        sanitize_text(raw, Path(svg_path).name)
        h = sha_bytes(raw.encode())
        sd = Path(staging_dir) / h[:16]
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "asset.svg").write_text(raw, encoding="utf-8")
    req = {"schema_version": "1.0", "kind": kind, "target_path": target_rel, "manifest_patch": entry,
           "sha256": h, "staged_utc": utc_now(), "status": "staged", "approval": None}
    save_json(sd / "stage.json", req)
    return {"staged": str(sd), **req}



def patch_library_manifest(lib, at: list[str], value, note: str = "") -> dict:
    """(0.3) data-only manifest patch (rig skeleton / pose specs / body box); SVG art still goes through stage/import.
    Validated, never overwrites silently (previous value recorded), appended to library/manifest_patches.jsonl."""
    from .. import rigmotion
    # (0.4.5) rigs.<rig>.angles.<view>.mouth_sets[...]; (0.5) also .eyes[...] / .mouths[...] (re-point imported face art,
    # e.g. one shared expression library used by several rigs)
    mouth_sets = len(at) >= 5 and at[2] == "angles" and at[4] in ("mouth_sets", "eyes", "mouths")
    if len(at) < 3 or at[0] != "rigs" or at[1] not in lib.manifest.get("rigs", {}) or (at[2] not in lib.PATCHABLE and not mouth_sets):
        raise StoryPipeError("PATCH_PATH", f"patchable: rigs.<existing rig>.{{{','.join(lib.PATCHABLE)}}}[...], got {'.'.join(at)}")
    m = json.loads(json.dumps(lib.manifest))
    node = m
    for key in at[:-1]:
        node = node.setdefault(key, {})
    prev = node.get(at[-1])
    node[at[-1]] = value
    errs = rigmotion.validate_rig(m["rigs"][at[1]])
    rr = m["rigs"][at[1]]
    if rr.get("attachments"):
        errs += rigmotion.validate_attachments(rr, {ang: read_svg(lib.file(av["base"])) for ang, av in rr["angles"].items()})
        for k, att in rr["attachments"].items():
            if att.get("art") and not lib.file(att["art"]).is_file():
                errs.append(f"attachment {k}: art {att['art']} not imported (stage + import the SVG first)")
    for ang, av in rr["angles"].items():  # (0.5) eye / default-mouth art must be imported
        if isinstance(av.get("eyes"), dict):
            errs += [f"eyes {ang}/{k}: art {rel} not imported" for k, rel in av["eyes"].items() if not lib.file(rel).is_file()]
        if isinstance(av.get("mouths"), dict):
            errs += [f"mouth {ang}/{k}: art {rel} not imported" for k, rel in av["mouths"].items() if not lib.file(rel).is_file()]
    for ang, av in rr["angles"].items():  # (0.4.5) mouth-set art must be imported and cover every viseme
        for mset, vs in (av.get("mouth_sets") or {}).items():
            errs += [f"mouth set {mset}/{ang}/{v}: art {rel} not imported" for v, rel in vs.items() if not lib.file(rel).is_file()]
            gap = sorted(set(av.get("mouths", {})) - set(vs))
            if gap:
                errs.append(f"mouth set {mset}/{ang}: misses visemes {gap}")
    sets = {ms for av in rr["angles"].values() for ms in (av.get("mouth_sets") or {})}
    errs += [f"mouth_set_for {e} -> unknown mouth set {ms}" for e, ms in (rr.get("mouth_set_for") or {}).items() if ms not in sets]
    if errs:
        raise StoryPipeError("PATCH_INVALID", "; ".join(errs))
    save_json(lib.manifest_path, m)
    lib.manifest = m
    rec = {"utc": utc_now(), "at": at, "previous_sha256": sha_bytes(json.dumps(prev, sort_keys=True).encode()) if prev is not None else None,
           "value_sha256": sha_bytes(json.dumps(value, sort_keys=True).encode()), "note": note}
    with open(lib.root / "manifest_patches.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    lib.write_index()
    return rec

def import_staged_asset(lib, stage_dir: Path) -> dict:
    req = load_json(Path(stage_dir) / "stage.json")
    dst = lib.file(req["target_path"])
    if dst.exists() and sha_file(dst) != req["sha256"]:
        raise StoryPipeError("WOULD_OVERWRITE", f"{req['target_path']} exists with different content; use a new revision path")
    dst.parent.mkdir(parents=True, exist_ok=True)
    src = Path(stage_dir) / ("asset.wav" if req.get("kind") == "sfx" else "asset.svg")
    shutil.copyfile(src, dst)
    patch = req.get("manifest_patch") or {}
    m = lib.manifest
    if patch.get("at"):  # (0.3.1) a staged file without a manifest entry (e.g. attachment art) is valid
        node = m
        for key in patch["at"][:-1]:
            node = node.setdefault(key, {})
        node[patch["at"][-1]] = patch["value"]
        save_json(lib.manifest_path, m)
    req["status"] = "imported"
    req["imported_utc"] = utc_now()
    save_json(Path(stage_dir) / "stage.json", req)
    lib.write_index()
    return req
