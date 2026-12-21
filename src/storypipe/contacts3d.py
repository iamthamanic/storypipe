"""Generate draft support candidates from a verified static room and its models."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from .models3d import catalog, layout, worker
from .util import load_json, save_json, sha_file, sha_json

DEFAULTS = {"seat": [300, 260, 800], "place": [100, 100, 200]}
ROLES = {"chair": "seat", "table": "place"}


def requests(scene, models, profiles):
    if scene["schema"] != "storypipe.room/1" or scene["status"] != "draft":
        raise ValueError("expected draft room/1")
    if set(profiles) != set(DEFAULTS):
        raise ValueError("expected seat and place profiles")
    for dims in profiles.values():
        if len(dims) != 3 or not all(type(v) is int and 1 <= v <= 10000 for v in dims):
            raise ValueError("expected width, depth and clearance in positive integer mm")
    spec = scene["spec"]
    if not spec["eyes"] or set(scene["views"]) != {f"room-{i}.png" for i in range(len(spec["eyes"]))}:
        raise ValueError("camera inventory mismatch")
    rebuilt = layout(spec, models)
    if sha_json(rebuilt) != sha_json(scene["layout"]):
        raise ValueError("stale placement or model revision")
    out = {}
    for key, inst in sorted(rebuilt["instances"].items()):
        row = models[inst["asset"]]
        role = ROLES.get(row["kind"])
        if role:
            if not inst.get("surface_mm"):
                raise ValueError("no horizontal anchor: " + key)
            out[key] = dict(role=role, revision=inst["revision"], asset=inst["asset"],
                            point_mm=inst["surface_mm"], size_mm=profiles[role])
    return out


def evaluate(path, library, destination, profiles):
    scene = load_json(path)
    rows = catalog(library)
    probes = requests(scene, rows, profiles)
    for name, digest in scene["views"].items():
        if sha_file(path.parent/name) != digest:
            raise ValueError("changed room view: " + name)
    worker(destination, dict(action="contacts", models=rows, library=str(library.resolve()),
                             spec=scene["spec"], layout=scene["layout"], probes=probes))
    raw = destination/"observations.json"
    result = load_json(raw)
    raw.unlink()
    if set(result) != set(probes):
        raise ValueError("missing observations")
    images = {}
    for name in sorted(scene["views"]):
        with Image.open(path.parent/name) as original:
            if original.size != (960, 600):
                raise ValueError("unexpected room dimensions")
            image = original.convert("RGB")
        draw = ImageDraw.Draw(image)
        for i, (key, probe) in enumerate(probes.items()):
            observation = result[key]["views"][name]
            if observation["visibility"] != "visible":
                continue
            x, y = observation["pixel"]
            color = "#ef604a" if result[key]["issues"] else "#42eedd"
            draw.ellipse((x-5,y-5,x+5,y+5), fill=color, outline="black", width=2)
            dx = 1 if x < 480 else -1
            tx, ty = (12 if dx == 1 else 760), 16 + (i*27)%550
            draw.line((x,y,tx+90,ty+10), fill=color, width=2)
            draw.rectangle((tx,ty,tx+185,ty+20), fill="#102539")
            draw.text((tx+5,ty+3),key+" / "+probe["role"],fill=color)
        image.save(destination/name)
        images[name] = sha_file(destination/name)
    for key, probe in probes.items():
        probe.update(result[key])
        probe["status"] = "blocked" if probe["issues"] else "candidate"
    save_json(destination/"contacts.json", dict(schema="storypipe.contacts/1", status="draft",
              scene_sha256=sha_file(path), source_views=scene["views"], profiles_mm=profiles,
              contacts=probes, overlays=images))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scene", "library", "out"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--profiles", type=Path)
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink():
        parser.error("choose a new output directory")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as tmp:
        folder = Path(tmp)/"candidate"
        folder.mkdir()
        evaluate(args.scene, args.library, folder, load_json(args.profiles) if args.profiles else DEFAULTS)
        folder.rename(args.out)


if __name__ == "__main__":
    main()
