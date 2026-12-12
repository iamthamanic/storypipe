"""Generic reference renderer for the render3d contract tests (not the production renderer, which is the private Three.js
PoC behind a bridge). Orthographic, flat silhouette + outline of the GLB's first mesh, optional screen UI on the +Z face,
projected pivot and contact points. Deterministic; usage: render3d_ref.py --job job.json --out dir --project root."""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path


def write_box_glb(path: Path, size=(0.072, 0.15, 0.009)):
    """Minimal glTF 2.0 binary: one box mesh (positions + indices), embedded buffer only."""
    sx, sy, sz = (s / 2 for s in size)
    pos = [(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)]
    idx = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    pb = b"".join(struct.pack("<3f", *p) for p in pos)
    ib = b"".join(struct.pack("<H", i) for i in idx)
    ib += b"\0" * ((4 - len(ib) % 4) % 4)
    binb = pb + ib
    doc = {"asset": {"version": "2.0", "generator": "storypipe-test"}, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
           "buffers": [{"byteLength": len(binb)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(pb)}, {"buffer": 0, "byteOffset": len(pb), "byteLength": len(idx) * 2}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-sx, -sy, -sz], "max": [sx, sy, sz]},
                         {"bufferView": 1, "componentType": 5123, "count": len(idx), "type": "SCALAR"}]}
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(binb), 0x004E4942) + binb
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)


def read_positions(path: Path):
    b = path.read_bytes()
    jl = struct.unpack("<I", b[12:16])[0]
    doc = json.loads(b[20:20 + jl])
    binb = b[20 + jl + 8:]
    acc = doc["accessors"][doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
    bv = doc["bufferViews"][acc["bufferView"]]
    off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return [struct.unpack_from("<3f", binb, off + 12 * i) for i in range(acc["count"])]


def rot(p, yaw, pitch):
    x, y, z = p
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    x, z = c * x + s * z, -s * x + c * z
    c, s = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    y, z = c * y - s * z, s * y + c * z
    return x, y, z


def hull(pts):
    pts = sorted(set(pts))
    if len(pts) < 3:
        return pts
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def main(argv):
    from PIL import Image, ImageDraw
    from storypipe.compose import homography
    a = dict(zip(argv[::2], argv[1::2]))
    job = json.loads(Path(a["--job"]).read_text())
    out, root = Path(a["--out"]), Path(a["--project"])
    verts = read_positions(root / job["model"]["path"])
    lo = [min(v[i] for v in verts) for i in range(3)]
    hi = [max(v[i] for v in verts) for i in range(3)]
    nm = job["normalization"]
    axis = "xyz".index(nm.get("meters_axis", "y"))
    k = float(nm.get("meters", hi[axis] - lo[axis])) / max(1e-9, hi[axis] - lo[axis])  # one uniform scale
    ctr = [(lo[i] + hi[i]) / 2 for i in range(3)]
    bbox = lambda q: [lo[i] + (hi[i] - lo[i]) * q[i] - ctr[i] for i in range(3)]
    W, H = job["size"]
    ppm = float(job["camera"]["pixels_per_meter"])
    style = job.get("style") or {}
    frames = []
    for f in job["frames"]:
        yaw, pitch = float(f.get("yaw_deg", 0)), float(f.get("pitch_deg", 0))
        proj = lambda p: (W / 2 + rot([c * k for c in p], yaw, pitch)[0] * ppm, H / 2 - rot([c * k for c in p], yaw, pitch)[1] * ppm)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        poly = hull([tuple(round(c, 3) for c in proj([v[i] - ctr[i] for i in range(3)])) for v in verts])
        d.polygon(poly, fill=tuple(style.get("fill", [40, 40, 48, 255])), outline=tuple(style.get("outline", [0, 0, 0, 255])), width=int(style.get("outline_px", 3)))
        projected = {"pivot": [round(v, 3) for v in proj([0, 0, 0])] + [True]}
        for c in job.get("contacts") or []:
            q = bbox(c["pos"])
            z = rot([v * k for v in q], yaw, pitch)[2]
            projected[c["id"]] = [round(v, 3) for v in proj(q)] + [z >= -1e-9]
        sc = job.get("screen")
        if sc and f.get("screen_ui"):
            r = sc["rect"]
            quad = [bbox([r["x0"], r["y1"], 1.0]), bbox([r["x1"], r["y1"], 1.0]), bbox([r["x1"], r["y0"], 1.0]), bbox([r["x0"], r["y0"], 1.0])]
            normal_z = rot((0, 0, 1), yaw, pitch)[2]
            if normal_z > 1e-6:  # the screen faces the camera (a back view shows no UI)
                ui = Image.open(root / f["screen_ui"]["path"]).convert("RGBA")
                dst = [proj(q) for q in quad]
                Hm = homography(dst, [(0, 0), (ui.width, 0), (ui.width, ui.height), (0, ui.height)])
                co = [Hm[0][0], Hm[0][1], Hm[0][2], Hm[1][0], Hm[1][1], Hm[1][2], Hm[2][0], Hm[2][1]]
                warped = ui.transform((W, H), Image.Transform.PERSPECTIVE, co, resample=Image.Resampling.NEAREST)
                mask = Image.new("L", (W, H), 0)
                ImageDraw.Draw(mask).polygon(dst, fill=255)
                im.paste(warped, (0, 0), mask)
                projected["screen_tl"] = [round(v, 3) for v in dst[0]] + [True]
        name = f"{f['id']}.png"
        im.save(out / name)
        frames.append({"id": f["id"], "path": name, "projected": projected})
    (out / "output.json").write_text(json.dumps({"schema": "storypipe.render3d.output/1.0", "job_sha256": job["job_sha256"],
                                                 "renderer": {"name": "storypipe-test-reference", "version": "1"}, "frames": frames}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
