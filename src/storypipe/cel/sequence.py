"""Render a JSON timeline of captured sets, upright actors and anchored props."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image
from .sets import Camera, bearing, build


def capture(data, style, view, cache):
    # A change in one camera or its pixels leaves other views reusable.
    part = dict(data, views=[data["views"][view]], frames=[data["frames"][view]])
    key = hashlib.sha256(json.dumps([1, part, style], sort_keys=True,
                                    allow_nan=False).encode()).hexdigest()
    root = Path(cache)
    root.mkdir(exist_ok=True, parents=True)
    target = root / key
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "build"
            eye = np.array(part["views"][0]["eye_mm"], float)
            aim = np.array(part["views"][0]["target_mm"], float)
            foot = eye + (aim-eye)*5000/np.linalg.norm(aim-eye)
            build(part, style, stage, foot.tolist(), 1)
            try:
                stage.rename(target)
            except OSError:
                if not target.is_dir():
                    raise
    return target / "view_00"


def render(data, style, shot, cache, source):
    i = shot["view"]
    if type(i) is not int or not 0 <= i < len(data["views"]):
        raise ValueError("invalid view")
    folder = capture(data, style, i, cache)
    cam = Camera(data["views"][i], data["size"])
    bg = folder / ("assembled.png" if data["frames"][i]["moving"] else "back.png")
    scene = Image.open(bg).convert("RGBA")
    depth = np.asarray(Image.open(folder/"depth.png"), float)
    for path in folder.glob("prop-*-depth.png"):
        depth = np.minimum(depth, np.asarray(Image.open(path), float))
    depth *= 100000/65535
    rx, _, rz = cam.rays()
    layers, marks, contacts = [], {}, {}
    for item in shot["items"]:
        name = item["id"]
        if name in marks:
            raise ValueError("duplicate item")
        if "attach" in item:
            parent, socket, pivot = item["attach"]
            if parent not in marks:
                raise ValueError("attachment parent must precede child")
            foot = (np.array(marks[parent]["foot"]) +
                    np.array(contacts[parent][socket]) - np.array(item["anchors"][pivot]))
        else:
            foot = np.asarray(item["foot"], float)
        h = float(item["height"])
        if foot.shape != (3,) or not np.isfinite(foot).all() or not 0 < h <= 50000:
            raise ValueError("invalid mark")
        angle = bearing(cam.eye, foot, item.get("facing", 0))
        views = item["views"]
        if angle not in views:
            raise ValueError(f"{name} missing {angle}")
        sprite = Image.open(Path(source)/views[angle]).convert("RGBA")
        x,y,z = cam.project(foot)
        top = cam.project(foot+[0,h,0])[1]
        height = round(y-top)
        width = round(height*sprite.width/sprite.height)
        if not (0 < height <= 8192 and 0 < width <= 8192):
            raise ValueError("invalid projection")
        canvas = Image.new("RGBA", scene.size)
        canvas.alpha_composite(sprite.resize((width,height), Image.Resampling.LANCZOS),
                               (round(x-width/2),round(top)))
        dx,_,dz = foot-cam.eye
        denom = dx*rx+dz*rz
        plane = (dx*dx+dz*dz)/np.maximum(denom,1e-8)
        visible = (denom>0) & ((depth==0)|(depth>=99999)|(plane<=depth+18))
        canvas.putalpha(Image.fromarray(np.where(visible,np.asarray(canvas)[:,:,3],0).astype("uint8")))
        layers.append((z, canvas))
        marks[name] = dict(angle=angle, foot=foot.tolist())
        contacts[name] = item.get("anchors", {})
    for check in shot.get("contacts", []):
        def point(pair):
            obj, key = pair
            delta = np.asarray(contacts[obj][key],float)
            if delta.shape != (3,) or not np.isfinite(delta).all():
                raise ValueError("invalid anchor")
            return marks[obj]["foot"] + delta
        if not np.linalg.norm(point(check["a"])-point(check["b"])) <= float(check["mm"]) < 50000:
            raise ValueError("contact out of tolerance")
    for _, layer in sorted(layers,key=lambda v:-v[0]):
        scene.alpha_composite(layer)
    return scene, marks


def run(plan, output, cache):
    plan = Path(plan)
    root = plan.parent
    data = json.loads(plan.read_text())
    style = json.loads((root/data["style"]).read_text())
    output = Path(output)
    if not data["frames"]:
        raise ValueError("empty timeline")
    output.mkdir(parents=True,exist_ok=False)
    report = []
    for n, shot in enumerate(data["frames"]):
        plates = json.loads((root/shot["plates"]).read_text())
        image, marks = render(plates,style,shot,cache,root)
        image.save(output/f"{n:06}.png")
        report.append(marks)
    (output/"marks.json").write_text(json.dumps(report,indent=2))


if __name__ == "__main__":
    run(*sys.argv[1:])
