"""Local static GLB collections. Run python -m storypipe.models3d --help."""
import argparse
import io
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image

from .render3d import glb_info
from .stage_review import room
from .util import check_id, inside, load_json, save_json, sha_file, sha_json


def validate(path):
    info = glb_info(path)
    buf = path.read_bytes()
    length, size = struct.unpack_from("<II", buf, 8)
    if length != len(buf) or 28 + size > length:
        raise ValueError("invalid GLB size")
    doc = json.loads(buf[20:20+size])
    n, tag = struct.unpack_from("<I4s", buf, 20+size)
    if tag != b"BIN\0" or size+28+n != length or len(doc["buffers"]) != 1:
        raise ValueError("expected one binary buffer")
    if (doc["asset"]["version"] != "2.0" or not info["meshes"] or
            doc.get("animations") or doc.get("skins") or doc.get("extensionsRequired") or
            any("uri" in entry for key in ("images","buffers") for entry in doc.get(key, []))):
        raise ValueError("expected self-contained static GLB 2.0 without required extensions")
    if any(p.get("mode", 4) != 4 or p.get("targets") or "POSITION" not in p["attributes"]
           for mesh in doc["meshes"] for p in mesh["primitives"]):
        raise ValueError("static triangle meshes required")
    if not 0 <= n-doc["buffers"][0]["byteLength"] <= 3:
        raise ValueError("buffer length mismatch")
    for v in doc["bufferViews"]:
        start = v.get("byteOffset", 0)
        if v["buffer"] != 0 or start < 0 or not 0 < v["byteLength"] <= n-start:
            raise ValueError("invalid buffer view")
    for image in doc.get("images", []):
        if image.get("mimeType") not in ("image/png", "image/jpeg") or "bufferView" not in image:
            raise ValueError("expected embedded PNG or JPEG")
        view = doc["bufferViews"][image["bufferView"]]
        offset = size+28+view.get("byteOffset",0)
        with Image.open(io.BytesIO(buf[offset:offset+view["byteLength"]])) as im:
            if im.format != {"image/png":"PNG","image/jpeg":"JPEG"}[image["mimeType"]]:
                raise ValueError("texture format mismatch")
            im.verify()
    return info


def worker(folder, job):
    save_json(folder/"job.json", job)
    subprocess.run(["blender", "-b", "--factory-startup", "--disable-autoexec", "-t", "2",
                    "--python-exit-code", "1", "-P", str(Path(__file__).with_name("_model_worker.py")),
                    "--", str(folder.resolve())], check=True, timeout=900)
    (folder/"job.json").unlink()


def check_preview(file):
    with Image.open(file) as im:
        im.load()
        if im.format != "PNG" or im.convert("L").getextrema()[1]-im.convert("L").getextrema()[0] < 12:
            raise ValueError("empty preview")


def catalog(folder):
    doc = load_json(folder/"models.json")
    if doc["schema"] != "storypipe.models/1" or not doc["models"]:
        raise ValueError("unsupported collection")
    for name, row in doc["models"].items():
        check_id(name)
        if sha_file(inside(folder, name+".glb")) != row["sha256"]:
            raise ValueError("GLB changed: "+name)
        if sha_json({k:v for k,v in row.items() if k != "revision"}) != row["revision"]:
            raise ValueError("record changed: "+name)
        if sha_file(inside(folder, name+".png")) != row["preview_sha256"]:
            raise ValueError("preview changed: "+name)
    return doc["models"]


def ingest(recipe, folder):
    rows = {}
    for item in load_json(recipe)["models"]:
        name = check_id(item["id"])
        height = item["height_mm"]
        if (name in rows or type(height) is not int or not 1 <= height <= 20000 or
                item["kind"] not in ("chair","table","cabinet","prop") or
                item.get("yaw", 0) not in (0,90,180,270) or
                not all(isinstance(item.get(k), str) and item[k].strip()
                        for k in ("source","license","version"))):
            raise ValueError("invalid model recipe: "+name)
        source = inside(recipe.parent, item["file"])
        info = validate(source)
        target = folder/(name+".glb")
        shutil.copyfile(source, target)
        rows[name] = {k:item[k] for k in ("source","license","version","kind","height_mm")}
        rows[name].update(sha256=sha_file(target), glb=info, yaw=item.get("yaw",0), status="draft")
    if not rows:
        raise ValueError("empty collection")
    worker(folder, {"action":"inspect", "models":rows})
    metrics = load_json(folder/"metrics.json")
    (folder/"metrics.json").unlink()
    for name, row in rows.items():
        check_preview(folder/(name+".png"))
        row.update(metrics[name], preview_sha256=sha_file(folder/(name+".png")))
        row["revision"] = sha_json(row)
    save_json(folder/"models.json", {"schema":"storypipe.models/1", "models":rows})
    catalog(folder)


def layout(spec, models):
    items, placed = [], {}
    w,h,d = spec["mm"]
    grid = spec["grid"]
    if min(w,h,d,grid) <= 0 or (w//grid+1)*(d//grid+1) > 500000:
        raise ValueError("invalid or excessive placement grid")
    for inst in spec["models"]:
        name = check_id(inst["id"])
        key = inst["asset"]
        row = models[key]
        a,b,c = row["bounds_mm"]
        x,z = inst["prefer_mm"]
        if not all(type(v) is int for v in (x,z)):
            raise ValueError("integer placement required")
        items.append([name,"model",a,b,c,x,z,None])
        placed[name] = {"asset":key,"revision":row["revision"]}
    if not items or spec.get("items"):
        raise ValueError("use models instead of proxy items")
    result = room({**spec,"items":items})
    for name, instance in placed.items():
        row = models[instance["asset"]]
        x,_,z = result["anchors_mm"][name]
        instance["floor_mm"] = [x,0,z]
        a,b,c = row["bounds_mm"]
        instance["collision_mm"] = [[x-a/2,0,z-c/2],[x+a/2,b,z+c/2]]
        anchor = row["surface_mm"]
        if anchor:
            instance["surface_mm"] = [x+anchor[0],anchor[1],z+anchor[2]]
    result["instances"] = placed
    return result


def render(spec_path, collection, folder):
    spec = load_json(spec_path)
    models = catalog(collection)
    scene = layout(spec, models)
    if not spec["eyes"] or not 0 < spec["half_width"] <= 100:
        raise ValueError("invalid camera")
    for xyz in [spec["target"], *spec["eyes"]]:
        if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz):
            raise ValueError("invalid coordinates")
    worker(folder, {"action":"render", "models":models, "library":str(collection.resolve()),
                    "layout":scene,"spec":spec})
    views = {}
    for i in range(len(spec["eyes"])):
        file = folder/f"room-{i}.png"
        check_preview(file)
        views[file.name] = sha_file(file)
    save_json(folder/"scene.json", {"schema":"storypipe.room/1", "spec":spec,
                                     "layout":scene, "views":views, "status":"draft"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("import","render"):
        cmd = sub.add_parser(action)
        cmd.add_argument("recipe", type=Path)
        if action == "render":
            cmd.add_argument("collection", type=Path)
        cmd.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    if args.output.is_symlink() or out.exists():
        parser.error("choose a new output directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp)/"candidate"
        folder.mkdir()
        if args.action == "import":
            ingest(args.recipe, folder)
        else:
            render(args.recipe, args.collection, folder)
        folder.rename(out)


if __name__ == "__main__":
    main()
