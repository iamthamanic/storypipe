"""Offline MotionLib clip and metric room previews. Y up, open front at +Z."""
import hashlib
import json
import math
from itertools import product

import numpy as np
from PIL import Image, ImageColor

from .rigmotion import validate_keys
from .procedural.scene import CameraSpec, project_world_point


def import_clip(raw, digest, poses, fps, target, line):
    """Import one nonlooping MotionLib StoryPipe export at its original rate."""
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("motion digest mismatch")
    source = json.loads(raw)
    (name,) = source["clips"]
    clip = source["clips"][name]
    (event,) = source["events"]
    (action,) = source["actions"]
    if (event["channel"] != "clip" or event["value"] != name or
            event["action"] != action["id"] or event["at"]["edge"] != "start"
            or clip["loop"] is not False or source["review"]["fps"] != fps
            or type(fps) is not int or fps <= 0 or not target or not line):
        raise ValueError("unsupported clip binding or rate")
    keys = clip["keys"]
    if (not keys or validate_keys(keys, set(poses)) or
            any(type(k.get("frames")) is not int or set(k) != {"frames", "pose"} for k in keys)):
        raise ValueError("invalid pose or duration")
    event.update(target=target, at={"line_id": line, "edge": "start"})
    source["review"]["status"] = "needs_review"
    return source


def room(spec):
    """Integer mm. Fit furniture on nearest free grid point with stable tie breaks."""
    w, h, d = spec["mm"]
    grid = spec["grid"]
    if any(type(n) is not int or n <= 0 for n in (w, h, d, grid)):
        raise ValueError("invalid dimensions")
    boxes, taken, anchors = [], [], {}

    def add(x, y, z, width, height, depth, color):
        if min(width, height, depth) > 0:
            boxes.append(([x, y, z], [width, height, depth], color))

    add(0, -80, 0, w, 80, d, "#cba380")
    for x in (-80, w):
        add(x, 0, 0, 80, h, d, "#78989d")
    edge = 0
    for kind, x, y, a, b in sorted(spec["openings"], key=lambda o: o[1]):
        if not (edge <= x < x+a <= w and 0 <= y < y+b <= h and
                (kind == "door" and y == 0 or kind == "window" and y > 0)):
            raise ValueError("invalid back wall opening")
        add(edge, 0, -80, x-edge, h, 80, "#a8c7c2")
        add(x, 0, -80, a, y, 80, "#a8c7c2")
        add(x, y+b, -80, a, h-y-b, 80, "#a8c7c2")
        if kind == "door":
            taken.append((x, 0, x+a, a))
        else:
            add(x, y-40, -80, a, 40, 160, "#fff3ce")
            add(x+a//2, y, -60, 35, b, 40, "#fff3ce")
        edge = x+a
    add(edge, 0, -80, w-edge, h, 80, "#a8c7c2")
    sills = [(x, y-40, x+a) for kind,x,y,a,_ in spec["openings"] if kind == "window"]
    for name, kind, a, b, c, u, v, color in spec["items"]:
        if name in anchors or kind not in ("table", "chair", "cabinet", "model") or min(a,b,c) < (1 if kind == "model" else 160):
            raise ValueError("invalid item")
        candidates = product(range(0, w-a+1, grid), range(0, d-c+1, grid))
        free = ((x,z) for x,z in candidates if all(
            x+a <= l or x >= r or z+c <= back or z >= front for l,back,r,front in taken)
                and (kind != "model" or z >= 80 or all(
                    b <= height or x+a <= left or x >= right for left,height,right in sills)))
        try:
            x,z = min(free, key=lambda p: ((p[0]-u)**2+(p[1]-v)**2, p))
        except ValueError as exc:
            raise ValueError("no space for " + name) from exc
        taken.append((x,z,x+a,z+c))
        anchors[name] = [x+a/2, b, z+c/2]
        if kind == "model":
            if b > h:
                raise ValueError("model too tall")
            continue
        if kind == "cabinet":
            add(x, 0, z, a,b,c,color)
            for i in range(1,4):
                add(x+20, b*i//4, z+c-20, a-40, 20, 20, "#533647")
        else:
            add(x,b-60,z,a,60,c,color)
            for dx,dz in product((20,a-80),(20,c-80)):
                add(x+dx,0,z+dz,60,b-60,60,"#543d43")
            if kind == "chair":
                if b+410 > h:
                    raise ValueError("chair too tall")
                add(x,b,z,a,410,50,color)
        if b > h:
            raise ValueError("item too tall")
    return {"boxes_mm": boxes, "anchors_mm": anchors}


def render_room(layout, eye, target, half_width):
    """Orthographic box rasterizer with per-pixel depth, returning RGB."""
    cam = CameraSpec(width_px=960, height_px=600, eye=eye, target=target,
                     ortho_half_w=half_width, ortho_half_h=half_width*600/960, far=50)
    rgb = np.full((600,960,3), [233,242,248], dtype=np.uint8)
    depth = np.full((600,960), np.inf)
    for origin, size, color in layout["boxes_mm"]:
        points = {}
        for bits in product(range(2), repeat=3):
            p = project_world_point((np.array(origin)+np.array(size)*bits)/1000, cam)
            if not p["in_frustum"]:
                raise ValueError("room outside camera")
            points[bits] = np.array([p["x_px"],p["y_px"],p["depth_m"]])
        for axis, light in enumerate((0.72,1.0,0.89)):
            for side in range(2):
                a,b,c,d = [p for k,p in points.items() if k[axis] == side]
                u,v = b-a,c-a
                mat = np.column_stack((u[:2],v[:2]))
                if abs(np.linalg.det(mat)) < 1e-8:
                    continue
                x,y = np.min([a,b,c,d],axis=0)[:2].astype(int)
                X,Y = np.ceil(np.max([a,b,c,d],axis=0)[:2]).astype(int)
                yy,xx = np.mgrid[y:Y,x:X]
                i,j = np.linalg.inv(mat) @ np.array([(xx+.5-a[0]).ravel(),(yy+.5-a[1]).ravel()])
                z = a[2]+i*u[2]+j*v[2]
                mask = ((i>=0)&(i<=1)&(j>=0)&(j<=1)&(z<depth[yy,xx].ravel())).reshape(xx.shape)
                idx = yy[mask],xx[mask]
                depth[idx] = z.reshape(xx.shape)[mask]
                rgb[idx] = np.array(ImageColor.getrgb(color))*light
    return Image.fromarray(rgb)


def tabletop(joints, center, width, depth, cam):
    """Vertical capsule clearance on a finite tabletop. Reject edge ambiguity."""
    x,y,z = center
    gaps = {}
    pixels = {}
    for j in joints:
        low = min((j.origin,j.tip), key=lambda p:p[1])
        for p in (j.origin,j.tip):
            if abs(p[0]-x)+j.radius > width/2 or abs(p[2]-z)+j.radius > depth/2:
                raise ValueError("hand beyond work surface")
        gaps[j.name] = round((low[1]-j.radius-y)*1000,6)
        pair = [project_world_point((low[0],height,low[2]),cam)
                for height in (low[1]-j.radius,y)]
        if not all(p["in_frustum"] for p in pair):
            raise ValueError("contact off camera")
        pixels[j.name] = round(math.dist(*[(p["x_px"],p["y_px"]) for p in pair]),5)
    return {"gap_mm": gaps, "distance_px": pixels,
            "touch": bool(gaps) and -0.5 <= min(gaps.values()) <= 1}
