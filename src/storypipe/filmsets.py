"""Offline GLB film sets -> versioned draft StoryPipe background sequences."""
import argparse
import math
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageFilter

from .cel.plate import settings, shade
from .library import Library
from .models3d import validate
from .util import check_id, inside, load_json, save_json, sha_file


def require(condition, message):
    if not condition:
        raise ValueError(message)


def numeric(value, lo, hi):
    return type(value) in (float, int) and lo <= value <= hi


def point(coords):
    require(isinstance(coords, list) and len(coords) == 3 and
            all(numeric(v, -100000, 100000) for v in coords), "bad XYZ in mm")
    return coords


def plan(recipe):
    require(recipe["schema"] == "storypipe.filmset/1", "unknown version")
    check_id(recipe["id"])
    require(recipe.get("capture", "lit") in ("lit", "albedo"), "unknown capture mode")
    w, h = recipe["resolution"]
    require(all(type(v) is int and 64 <= v <= 4096 for v in (w,h)), "invalid size")
    require(recipe.get("look", "natural") in ("natural", "toon", "cel"), "unknown look")
    if recipe.get("look") == "cel":
        settings(recipe.get("cel", {}))
    else:
        require("cel" not in recipe, "cel options require cel look")
    require(all(numeric(recipe.get(k,1), 0, 20) for k in ("ambient","sun")), "invalid light")
    samples = recipe.get("samples",8)
    require(type(samples) is int and 1 <= samples <= 256, "invalid samples")
    walls = recipe.get("cutaway_nodes", [])
    require(isinstance(walls, list) and all(isinstance(s,str) and s for s in walls), "invalid walls")
    for name, pos in recipe.get("marks_mm", {}).items():
        check_id(name)
        point(pos)
    frames, names = [], set()
    for shot in recipe["shots"]:
        name = check_id(shot["id"])
        require(name not in names, "duplicate shot")
        names.add(name)
        n = shot.get("frames",1)
        require(type(n) is int and 1 <= n <= 2000, "invalid duration")
        require((n > 1) == ("end_eye_mm" in shot) and
                (n > 1 or "end_target_mm" not in shot), "camera path needs endpoints")
        lens = shot.get("lens_mm", 35)
        require(numeric(lens, 8, 200), "invalid lens")
        for i in range(n):
            t = i/max(n-1,1)
            def position(k):
                start, end = point(shot[k]), point(shot.get("end_"+k,shot[k]))
                return [a+(b-a)*t for a,b in zip(start,end)]
            eye, target = position("eye_mm"), position("target_mm")
            distance = math.dist(eye,target)
            require(10 < distance < 99000, "invalid camera distance")
            plane = shot.get("plane_mm", distance)
            require(numeric(plane,1,99000), "invalid actor plane")
            frames.append(dict(key=f"f{len(frames):06d}", shot=name, eye_mm=eye,
                               target_mm=target, lens_mm=lens, plane_mm=plane))
    require(frames, "missing shots")
    return frames


def stage(recipe, source, output):
    models = []
    for item in [recipe["room"], *recipe.get("props",[])]:
        key = check_id(item["id"])
        require((key == "room") == (not models) and
                all(m["id"] != key for m in models), "expected room then unique props")
        require(all(isinstance(item.get(k),str) and item[k].strip()
                    for k in ("source","license","version")), "missing model provenance")
        height = item["height_mm"]
        yaw = item.get("yaw",0)
        require(type(height) is int and 1 <= height <= 50000 and yaw in (0,90,180,270),
                "bad scale or yaw")
        offset = point(item.get("offset_mm",[0,0,0]))
        path = inside(source,item["file"])
        info = validate(path)
        stored = output/("asset-"+key+".glb")
        shutil.copyfile(path,stored)
        digest = sha_file(stored)
        require(item.get("sha256",digest) == digest, "model hash mismatch")
        models.append(dict(id=key, height_mm=height, yaw=yaw, offset_mm=offset,
                           file=stored.name, sha256=digest, inventory=info))
    return models


def layers(image, depth, plane, look, options=None):
    """Cycles Z is camera-axis distance in metres. Only nearer opaque pixels cover a sprite."""
    z = np.asarray(depth, dtype=np.float32)*(100000/65535)
    require(z.shape == (image.height,image.width) and (z < 99999).any(), "empty camera view")
    rgb = image.convert("RGB")
    if look == "toon":
        smooth = np.asarray(rgb.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.GaussianBlur(.7)),dtype=np.float32)
        colors = np.round(smooth/17)*17
        outline = np.zeros_like(z,dtype=bool)
        for axis in (0,1):
            dif = np.abs(np.diff(z,axis=axis)) > 75
            if axis == 0:
                outline[:-1,:] |= dif
            else:
                outline[:,:-1] |= dif
        colors[outline] = (34,36,49)
        rgb = Image.fromarray(colors.astype("uint8"))
    elif look == "cel":
        rgb = shade(rgb, z, options)
    front = rgb.copy()
    front.putalpha(Image.fromarray(np.where(z < plane-2,255,0).astype("uint8")))
    return rgb, front


def build(path, output):
    recipe = load_json(path)
    frames = plan(recipe)
    models = stage(recipe,path.parent,output)
    save_json(output/"job.json", dict(recipe=recipe,models=models,frames=frames))
    subprocess.run(["blender","-b","--factory-startup","--disable-autoexec","-t","2",
                    "--python-exit-code","1","-P",str(Path(__file__).with_name("_filmset_worker.py")),
                    "--",str(output.resolve())], check=True, timeout=900)
    observations = load_json(output/"observations.json")
    require(len(observations["frames"]) == len(frames), "incomplete render")
    views = {}
    for expected, row in zip(frames, observations["frames"]):
        require(all(row[k] == v for k,v in expected.items()), "frame mismatch")
        key = row["key"]
        source = output/(key+"-source.png")
        depth = output/(key+"-depth-0001.png")
        with Image.open(source) as image, Image.open(depth) as z:
            require(list(image.size)==recipe["resolution"] and z.mode in ("I;16","I"), "invalid buffers")
            back, front = layers(image,z,row["plane_mm"],recipe.get("look","natural"), recipe.get("cel"))
            z.save(output/(key+"-depth.png"))
        source.unlink()
        depth.unlink()
        shot = views.setdefault(row["shot"],{})
        for layer, pixels in (("back",back),("foreground",front)):
            name = key+"-"+layer+".png"
            pixels.save(output/name)
            shot.setdefault(layer,dict(raster=[],loop=False,shot_local=True))["raster"].append(name)
    background = dict(status="draft",source=recipe["room"]["source"],views=views)
    save_json(output/"manifest.json",dict(schema_version="1.0",backgrounds={recipe["id"]:background}))
    require(len(Library(output).build_index()["entries"])==2*len(views), "index mismatch")
    (output/"observations.json").unlink()
    save_json(output/"set.json",dict(schema="storypipe.filmset.result/1",status="draft",
              **observations, files={f.name:sha_file(f) for f in sorted(output.iterdir())}))


def integrate(bundle, library, destination):
    """Produce a separate candidate library. Never modify the reference or replace an ID."""
    result = load_json(bundle/"set.json")
    require(result["schema"] == "storypipe.filmset.result/1" and result["status"] == "draft",
            "expected draft film set")
    for name, digest in result["files"].items():
        require(sha_file(inside(bundle,name)) == digest,"changed render output")
    incoming = load_json(bundle/"manifest.json")["backgrounds"]
    key, = incoming
    check_id(key)
    manifest = load_json(library/"manifest.json")
    require(key not in manifest.setdefault("backgrounds",{}), "background already exists")
    require(not destination.resolve().is_relative_to(library.resolve()), "output within input")
    require(not any(p.is_symlink() for p in library.rglob("*")), "symlinks not supported")
    Library(library).build_index()
    shutil.copytree(library,destination)
    prefix = Path("filmsets")/key
    (destination/prefix).mkdir(parents=True)
    background = incoming[key]
    background["status"] = "draft"
    for view in background["views"].values():
        require(set(view) == {"back","foreground"}, "missing layer")
        for layer in view.values():
            paths = []
            for name in layer["raster"]:
                require(name in result["files"] and Path(name).name == name and name.endswith(".png"),
                        "untracked raster")
                shutil.copyfile(inside(bundle,name),destination/prefix/name)
                paths.append((prefix/name).as_posix())
            layer["raster"] = paths
    manifest["backgrounds"][key] = background
    save_json(destination/"manifest.json",manifest)
    Library(destination).write_index()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--with-library",type=Path,
                        help="use a rendered bundle instead of a recipe and stage a new library copy")
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink():
        parser.error("choose a new destination")
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=args.out.parent) as tmp:
        target = Path(tmp)/"candidate"
        if args.with_library:
            integrate(args.recipe,args.with_library,target)
        else:
            target.mkdir()
            build(args.recipe,target)
        target.rename(args.out)


if __name__ == "__main__":
    main()
