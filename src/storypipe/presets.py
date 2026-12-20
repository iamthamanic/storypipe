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


def settings(bundle):
    identity(bundle, "series_preset")
    require(set(bundle) == {"id", "version", "profiles", "requires"}, "unexpected or missing preset keys")
    required = bundle["requires"]
    require(isinstance(required, list) and all(isinstance(m, str) for m in required), "requires")
    missing = sorted(set(required) - AVAILABLE)
    require(not missing, f"unsupported capabilities: {missing}")
    profiles = bundle["profiles"]
    require(isinstance(profiles, dict) and profiles, "profiles must be a non-empty object")
    result = {}
    for kind, profile in profiles.items():
        require(kind in SECTIONS, f"unknown profile {kind}")
        identity(profile, kind)
        require(not set(profile) - {"id", "version", "settings", "metadata"}, f"unknown keys in {kind}")
        require(isinstance(profile.get("metadata", {}), dict), f"{kind}.metadata")
        values = profile.get("settings", {})
        require(isinstance(values, dict) and set(values) <= SECTIONS[kind], f"invalid settings in {kind}")
        for key, value in values.items():
            require(isinstance(value, list if key == "review_checklist" else dict), f"{kind}.{key}")
            result[key] = copy.deepcopy(value)
    return result


def resolve(document, merge):
    if "series_preset" not in document:
        return document
    bundle = document["series_preset"]
    base = settings(bundle)
    require(document.get("series_preset_sha256") == sha_json(bundle), "preset changed, rebind explicitly")
    return merge(base, document)


def bind(document, bundle):
    # Existing project overrides win. Embedding freezes the exact source for run snapshots.
    settings(bundle)
    return {**document, "series_preset": copy.deepcopy(bundle), "series_preset_sha256": sha_json(bundle)}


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
