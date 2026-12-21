"""Portable series presets. Bind explicitly, then replay entirely from project JSON."""
import argparse
import copy
import re
from pathlib import Path

from .errors import StoryPipeError
from .util import SAFE_ID, load_json, save_json, sha_json

# Each runtime section has one owner. Profiles never install code or select tools.
SECTIONS = {
    "production": {"format", "timing", "safe_area"},
    "style": {"captions"},
    "animation": {"character_requirements"},
    "render": {"encode"},
    "cinematography": {"director"},
    "audio": {"loudness"},
    "quality": {"review_checklist"},
    "asset_generation": set(),
    "physics": set(),
}
AVAILABLE = {"svg_2d", "part_rig", "visemes", "captions", "audio_mix"}


def require(ok, message):
    if not ok:
        raise StoryPipeError("PRESET_INVALID", message)


def identity(obj, location):
    require(isinstance(obj, dict), f"{location} must be an object")
    name, version = obj.get("id"), obj.get("version")
    require(isinstance(name, str) and SAFE_ID.fullmatch(name), f"{location}.id")
    require(isinstance(version, str) and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version),
            f"{location}.version must be major.minor.patch")


MODULES = {"auto_blink", "transition_fx"}
AVAILABLE.update(MODULES)
CORE = {"production", "animation", "style", "render"}


def settings(bundle):
    identity(bundle, "series_preset")
    keys = {"id", "version", "profiles", "requires"}
    # Unversioned prototype bundles retain their original section owners.
    modern = "schema_version" in bundle
    if modern:
        require(bundle["schema_version"] == "1.0", "unsupported preset schema_version")
        keys.update({"schema_version", "modules"})
        modules = bundle.get("modules")
        require(isinstance(modules, dict) and set(modules) == MODULES
                and all(type(v) is bool for v in modules.values()), "invalid module switches")
    require(set(bundle) == keys, "unexpected or missing preset keys")
    required = bundle["requires"]
    require(isinstance(required, list) and all(isinstance(m, str) for m in required), "requires")
    missing = sorted(set(required) - AVAILABLE)
    require(not missing, f"unsupported capabilities: {missing}")
    profiles = bundle["profiles"]
    require(isinstance(profiles, dict) and profiles, "profiles must be a non-empty object")
    owners = SECTIONS
    if modern:
        require(CORE <= profiles.keys(), "missing core profile")
        require(all(bundle["modules"].get(key, True) for key in required), "required module disabled")
        owners = {**SECTIONS, "animation": {"character_requirements", "blink"},
                  "render": {"encode", "director"}}
        require("cinematography" not in profiles, "put director in render for schema 1.0")
    result = {}
    for kind, profile in profiles.items():
        require(kind in SECTIONS, f"unknown profile {kind}")
        identity(profile, kind)
        require(not set(profile) - {"id", "version", "settings", "metadata"}, f"unknown keys in {kind}")
        require(isinstance(profile.get("metadata", {}), dict), f"{kind}.metadata")
        values = profile.get("settings", {})
        require(isinstance(values, dict) and set(values) <= owners[kind], f"invalid settings in {kind}")
        for key, value in values.items():
            require(isinstance(value, list if key == "review_checklist" else dict), f"{kind}.{key}")
            if modern and key == "director":
                require("blink" not in value, "put blink in animation")
            result[key] = copy.deepcopy(value)
    if "blink" in result:
        result.setdefault("director", {})["blink"] = result.pop("blink")
    return result


def resolve(document, merge):
    if "series_preset" not in document:
        require("series_preset_sha256" not in document, "preset missing for digest")
        return document
    bundle = document["series_preset"]
    base = settings(bundle)
    require(document.get("series_preset_sha256") == sha_json(bundle), "preset changed, rebind explicitly")
    return merge(base, document)


def enabled(data, name):
    return data.get("series_preset", {}).get("modules", {}).get(name, True)


def validate_effective(data):
    if "series_preset" not in data:
        return
    fmt = data.get("format")
    require(isinstance(fmt, dict), "format")
    for key in ("width", "height", "animation_fps", "delivery_fps", "sample_rate", "preview_width", "audio_channels"):
        require(type(fmt.get(key)) is int and fmt[key] > 0, f"invalid format.{key}")
    require(fmt["sample_rate"] % fmt["animation_fps"] == 0, "incompatible timebase")
    director = data.get("director")
    require(isinstance(director, dict) and isinstance(director.get("blink"), dict), "director.blink")
    blink = director["blink"]
    for key in ("interval_frames", "duration_frames"):
        require(type(blink.get(key)) is int and blink[key] > 0, f"invalid blink.{key}")
    require(type(blink.get("first_after_frames", 0)) is int and blink.get("first_after_frames", 0) >= 0,
            "invalid blink.first_after_frames")
    if not enabled(data, "transition_fx"):
        data["director"] = {**director, "transition_effects": {}}


def summary(data):
    b = data["series_preset"]
    return {"schema_version": b.get("schema_version", "prototype"), "id": b["id"], "version": b["version"],
            "sha256": data["series_preset_sha256"], "requires": sorted(b["requires"]),
            "modules": {key: enabled(data, key) for key in sorted(MODULES)},
            "profiles": {k: p["id"] + "@" + p["version"] for k, p in b["profiles"].items()}}


def resolved_record(data):
    keys = set().union(*SECTIONS.values())
    effective = {k: data[k] for k in sorted(keys) if k in data}
    return {**summary(data), "effective": effective, "effective_sha256": sha_json(effective)}


def bind(document, bundle):
    # Existing project overrides win. Embedding freezes the exact source for run snapshots.
    from .project import DEFAULTS, _merge
    candidate = {**document, "series_preset": copy.deepcopy(bundle), "series_preset_sha256": sha_json(bundle)}
    validate_effective(_merge(DEFAULTS, resolve(candidate, _merge)))
    return candidate


def main():
    parser = argparse.ArgumentParser(description="Bind a preset into a new project file for review")
    parser.add_argument("project", type=Path)
    parser.add_argument("preset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("output already exists")
    save_json(args.output, bind(load_json(args.project), load_json(args.preset)))


if __name__ == "__main__":
    main()
