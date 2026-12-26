"""Library validation and PCM WAV integrity check."""
from __future__ import annotations

from pathlib import Path

from ..errors import StoryPipeError
from ..svgsafe import read_svg, svg_ids


def validate_library(lib, fang_rules: dict | None = None) -> dict:
    errors, warnings = [], []
    try:
        fresh = lib.build_index()["entries"]
    except StoryPipeError as e:
        return {"status": "fail", "errors": [e.message], "warnings": [], "asset_count": 0}
    cur = lib.index
    if set(cur) != set(fresh):
        errors.append(f"index out of date: {len(set(fresh) ^ set(cur))} ids differ (run 'assets index')")
    for k, v in fresh.items():
        if k in cur and cur[k]["sha256"] != v["sha256"]:
            errors.append(f"hash mismatch {k}: file changed after indexing")
    fr = fang_rules or {}
    visible = set(fr.get("fang_visible_visemes", "BCDEGH"))
    from .. import rigmotion
    for rig, r in lib.manifest.get("rigs", {}).items():
        status = r.get("status") or "draft"
        candidate = status in ("draft", "candidate")
        # (0.8.1) incomplete candidates may diagnose; missing joint art / hand glyphs are warnings that
        # keep status≠approved (final blocked) but do not hard-fail preview validation.
        buck = warnings if candidate else errors
        for e in rigmotion.validate_rig(r):
            # Hand-shape gaps on candidate poses are warnings; structural skeleton errors stay hard.
            if candidate and ("hand shape" in e or "not in rig hands" in e):
                warnings.append(f"{rig}: {e}")
            else:
                errors.append(f"{rig}: {e}")
        joints = ((r.get("skeleton") or {}).get("joints") or {}) if isinstance(r.get("skeleton"), dict) else {}
        cached_ids = lib._last_svg_ids
        if joints:  # (0.6) a joint's part must exist in every view that gives it a pivot
            for ang, av in r["angles"].items():
                if str(av["base"]).lower().endswith(".png"):
                    continue  # (0.9) painted PNG rigs have no SVG part ids
                bp = lib.file(av["base"])
                ids = cached_ids.get(bp)
                if ids is None:
                    ids = frozenset(svg_ids(bp))
                al = ((r["skeleton"].get("aliases") or {}).get(ang) or {})
                for jn, jd in joints.items():
                    part = al.get(jd.get("part", jn), jd.get("part", jn))
                    if rigmotion.joint_pivot(jd, ang) is not None and part not in ids:
                        msg = f"{rig}/{ang}: joint {jn} part {part} missing in base art"
                        buck.append(msg)
        for body_v, heads in (r.get("view_combinations") or {}).items():  # (0.6) independent head / body views
            for hv in [body_v] + list(heads or []):
                if hv not in r["angles"]:
                    errors.append(f"{rig}: view_combinations uses unknown view {hv}")
        if r.get("attachments") and not any(str(av["base"]).lower().endswith(".png") for av in r["angles"].values()):
            roots = {ang: read_svg(lib.file(av["base"])) for ang, av in r["angles"].items()}
            errors += [f"{rig}: {e}" for e in rigmotion.validate_attachments(r, roots)]
        want = r.get("fang_count", 0)
        if r.get("species") in fr.get("species_fangs", {}) and fr["species_fangs"][r["species"]] != want:
            errors.append(f"{rig}: fang_count {want} contradicts species rule for {r['species']}")
        sets_seen = set()
        for angle, a in r["angles"].items():
            if angle == "back" and (a.get("mouths") or a.get("mouth_sets")):
                errors.append(f"{rig}/back: back view must not have mouths")
            for mset, vs in (a.get("mouth_sets") or {}).items():  # (0.4.5) a set must cover every default viseme
                sets_seen.add(mset)
                gap = sorted(set(a.get("mouths", {})) - set(vs))
                if gap:
                    errors.append(f"{rig}/{angle}: mouth set '{mset}' misses visemes {gap}")
            mouth_items = list(a.get("mouths", {}).items()) + [(v, rel) for vs in (a.get("mouth_sets") or {}).values() for v, rel in vs.items()]
            for v, rel in mouth_items:
                mp = lib.file(rel)
                if str(rel).lower().endswith(".png"):
                    if (mp, True) not in lib._last_png_ok:
                        from ..raster import inspect_png
                        inspect_png(lib.root, rel, True, root_resolved=lib.root, resolved_path=mp)
                    continue
                mids = cached_ids.get(mp)
                if mids is None:
                    mids = frozenset(svg_ids(mp))
                f = {i for i in mids if i.startswith("fang_")}
                if want == 0 and f:
                    errors.append(f"{rig}/{angle}/{v}: non-fanged rig contains fang geometry {sorted(f)}")
                elif want and v in visible:
                    expect = fr.get("profile_visible_fangs", 1) if angle.startswith("profile") else want
                    if len(f) != expect:
                        errors.append(f"{rig}/{angle}/{v}: expected {expect} visible fang ids, found {len(f)}")
        for expr, mset in (r.get("mouth_set_for") or {}).items():  # (0.4.5)
            if mset not in sets_seen:
                errors.append(f"{rig}: mouth_set_for '{expr}' -> '{mset}' but no view defines mouth set '{mset}'")
    from ..splitscreen.source import validate_library_sources
    errors += validate_library_sources(lib)
    return {"status": "pass" if not errors else "fail", "asset_count": len(fresh),
            "approved_count": sum(e["status"] == "approved" for e in fresh.values()), "errors": errors,
            "warnings": warnings, "note": "Technical validation only; not visual approval."}


def _check_wav(p: Path) -> None:
    """(0.4) sfx assets must be readable PCM WAV files."""
    import wave
    try:
        with wave.open(str(p), "rb") as w:
            if w.getnframes() <= 0:
                raise ValueError("empty")
    except Exception as e:  # noqa: BLE001
        raise StoryPipeError("BAD_SFX", f"{p.name}: not a readable PCM WAV ({e})") from None
