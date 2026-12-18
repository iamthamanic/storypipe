"""Production helpers: mandatory sets, reference renders, Katulu test plan."""
from __future__ import annotations

import shutil
from pathlib import Path

from ..errors import StoryPipeError
from ..library import Library
from ..util import save_json, utc_now
from .camera_presets import LIGHTING, PRESETS
from .import_pipeline import import_polyhaven_models
from .render import render_frame
from .scene_builder import PRESET_ASSETS, build_template
from .store import EnvironmentStore


def ensure_mandatory_sets(store: EnvironmentStore) -> dict:
    out = {}
    for preset, meta in PRESET_ASSETS.items():
        imported = import_polyhaven_models(store, meta["assets"])
        doc = build_template(preset, asset_ids=imported["assets"])
        store.put_template(doc)
        out[preset] = {"template_id": doc["id"], "assets": imported["assets"], "import_errors": imported.get("errors")}
    return out


def create_series_location(
    store: EnvironmentStore,
    *,
    template_id: str,
    location_id: str,
    title: str | None = None,
) -> dict:
    tpl = store.get_doc("templates", template_id)
    doc = store.put_location({
        "id": location_id,
        "template_id": template_id,
        "title": title or location_id,
        "preset": tpl.get("preset"),
        "category": tpl.get("category"),
        "background_id": location_id,
        "status": "HUMAN APPROVAL PENDING",
        "created_utc": utc_now(),
    })
    return doc


def bake_background_plate(
    store: EnvironmentStore,
    lib: Library,
    *,
    template_id: str,
    background_id: str,
    camera: str = "wide",
    lighting: str = "afternoon",
) -> dict:
    import base64

    tpl = store.get_doc("templates", template_id)
    cache_out = store.cache_root / "plates" / f"{background_id}_{camera}_{lighting}.png"
    rendered = render_frame(store, tpl, camera=camera, lighting=lighting, out=cache_out)
    bg_dir = lib.root / "backgrounds" / background_id
    bg_dir.mkdir(parents=True, exist_ok=True)
    dest_png = bg_dir / "establishing.png"
    dest_svg = bg_dir / "establishing.svg"
    shutil.copy2(cache_out, dest_png)
    # library.build_index requires SVG layers — embed PNG so compose/preflight stay fail-closed without a second pipeline.
    b64 = base64.b64encode(dest_png.read_bytes()).decode("ascii")
    dest_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920">'
        f'<image width="1080" height="1920" href="data:image/png;base64,{b64}"/></svg>\n',
        encoding="utf-8",
    )
    mpath = lib.root / "manifest.json"
    if mpath.is_file():
        from ..util import load_json

        m = load_json(mpath)
        bgs = m.setdefault("backgrounds", {})
        bgs[background_id] = {
            "description": f"Environment plate {background_id}",
            "source": "storypipe.environments",
            "status": "draft",  # human must promote to approved before final_ready
            "views": {
                "establishing": {
                    "back": f"backgrounds/{background_id}/establishing.svg",
                }
            },
        }
        save_json(mpath, m)
        lib.write_index()
    return {"background_id": background_id, "path": str(dest_svg), "png": str(dest_png),
            "library_status": "draft", **rendered}


def batch_reference_renders(store: EnvironmentStore, templates: dict[str, str], ref_dir: Path) -> list[dict]:
    ref_dir = Path(ref_dir)
    ref_dir.mkdir(parents=True, exist_ok=True)
    renders: list[dict] = []
    cam_cycle = ["establishing", "wide", "medium_two_shot", "close_up", "street_level"]
    light_cycle = ["morning", "afternoon", "evening", "overcast", "interior_day", "interior_evening"]
    for preset, tid in templates.items():
        tpl = store.get_doc("templates", tid)
        default_lit = PRESET_ASSETS.get(preset, {}).get("lighting_default", "afternoon")
        combos = [(c, default_lit) for c in cam_cycle]
        combos += [(cam_cycle[0], l) for l in light_cycle]
        seen = set()
        deduped = []
        for c, l in combos:
            if (c, l) in seen:
                continue
            seen.add((c, l))
            deduped.append((c, l))
        for cam, lit in deduped:
            out = ref_dir / f"{preset}_{cam}_{lit}.png"
            if out.is_file() and out.stat().st_size > 5000:
                renders.append({"output": str(out), "camera": cam, "lighting": lit, "preset": preset, "technical_status": "TECHNICAL PASS"})
                continue
            try:
                renders.append({**render_frame(store, tpl, camera=cam, lighting=lit, out=out), "preset": preset})
            except StoryPipeError as e:
                renders.append({"preset": preset, "camera": cam, "lighting": lit, "error": e.code, "message": e.message, "technical_status": "FAIL"})
    return renders


def katulu_test_episode_plan(loc_ids: dict[str, str]) -> dict:
    """Valid episode_plan v3.1 for fixture/Katulu hybrid E2E (3 scenes / locations)."""
    inv = loc_ids.get("investor_office") or loc_ids.get("office_modern") or "katulu_office_modern"
    down = loc_ids.get("downtown") or "katulu_downtown"
    return {
        "schema_version": "3.1",
        "kind": "storypipe.episode_plan",
        "episode_id": "ENVLIB_KATULU_TEST",
        "title": "Environment library Katulu integration (3 scenes)",
        "language": "en",
        "cast": {
            "KATULU": {"rig": "vlad", "species": "vampire", "voice_profile": "host.en", "character": "host"},
            "INVESTOR": {"rig": "bob", "species": "human", "voice_profile": "guest.en", "character": "guest"},
        },
        "blocks": [
            {
                "id": "S01_EXT",
                "background": {"id": down, "view": "establishing"},
                "environment": {"location_id": down, "lighting": "afternoon", "camera": "street_level"},
                "actors": [{"id": "k", "role": "KATULU", "view": "front", "position": [0.5, 0.85], "scale": 1, "z": 10}],
                "lines": [{"id": "L1", "speaker": "KATULU", "text": "Hello there.", "performance": "neutral"}],
                "shots": [{"id": "SH1", "line_id": "L1", "camera": "wide", "events": []}],
            },
            {
                "id": "S02_OFFICE",
                "background": {"id": inv, "view": "establishing"},
                "environment": {"location_id": inv, "lighting": "interior_day", "camera": "medium_two_shot",
                                "scene_instance_id": "inst_office_ep1"},
                "props": [{"id": "cup"}],
                "actors": [
                    {"id": "k", "role": "KATULU", "view": "front", "position": [0.35, 0.85], "scale": 1, "z": 10},
                    {"id": "i", "role": "INVESTOR", "view": "front", "position": [0.7, 0.85], "scale": 1, "z": 11},
                ],
                "lines": [{"id": "L2", "speaker": "KATULU", "text": "BOOM!", "performance": "happy"}],
                "shots": [{"id": "SH2", "line_id": "L2", "camera": "two", "events": []}],
            },
            {
                "id": "S03_OFFICE_EVENING",
                "background": {"id": inv, "view": "establishing"},
                "environment": {"location_id": inv, "lighting": "interior_evening", "camera": "close_up",
                                "scene_instance_id": "inst_office_ep1_evening", "overrides": {"lighting": "interior_evening"}},
                "actors": [{"id": "k", "role": "KATULU", "view": "front", "position": [0.5, 0.85], "scale": 1, "z": 10}],
                "lines": [{"id": "L3", "speaker": "KATULU", "text": "Bye now.", "performance": "neutral"}],
                "shots": [{"id": "SH3", "line_id": "L3", "camera": "wide", "events": []}],
            },
        ],
        "meta": {
            "purpose": "envlib_e2e",
            "g06_grip": "BLOCKED — environment library does not claim G06 grip/hand gates",
            "visual_status": "HUMAN APPROVAL PENDING",
        },
    }


def production_sheet(store: EnvironmentStore, plan: dict) -> dict:
    rows = []
    for block in plan.get("blocks") or []:
        env = block.get("environment") or {}
        lid = env.get("location_id") or block.get("background")
        row = {"block": block.get("id"), "location_id": lid}
        if lid:
            try:
                row["location"] = store.get_doc("locations", lid)
                tpl_id = row["location"].get("template_id")
                row["template"] = store.get_doc("templates", tpl_id)
            except StoryPipeError as e:
                row["error"] = e.code
        rows.append(row)
    return {"episode_id": plan.get("episode_id"), "rows": rows, "utc": utc_now()}
