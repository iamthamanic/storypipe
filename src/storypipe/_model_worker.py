"""Static furniture inspection and preview worker. Executed only by Blender."""
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

import bpy
from mathutils import Matrix, Vector


def world(p):
    # StoryPipe Y-up, +Z front -> Blender Z-up, -Y front.
    return Vector((p[0], -p[2], p[1]))


def setup():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = 'CYCLES'
    s.cycles.samples = 16
    s.cycles.use_denoising = False
    s.cycles.seed = 13
    s.cycles.max_bounces = 3
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    s.world = bpy.data.worlds.new("Sky")
    s.world.use_nodes = True
    s.world.node_tree.nodes["Background"].inputs[0].default_value = (.78,.86,1,1)
    bpy.ops.object.light_add(type='SUN', location=(0,0,6))
    sun = bpy.context.object
    sun.rotation_euler = (math.radians(26),math.radians(-18),math.radians(12))
    sun.data.energy = 2.4
    sun.data.angle = .22
    bpy.ops.object.camera_add()
    s.camera = bpy.context.object
    s.camera.data.type = 'ORTHO'
    s.camera.data.clip_start = .001
    return s


def camera(scene, eye, target, span, width, height):
    cam = scene.camera
    cam.location = world(eye)
    direction = world(target)-cam.location
    if direction.length < .001:
        raise ValueError("camera coincides with target")
    cam.rotation_euler = direction.to_track_quat('-Z','Y').to_euler()
    cam.data.ortho_scale = span
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    bpy.context.view_layer.update()
    return cam


def picture(scene, eye, target, span, file, width, height):
    cam = camera(scene, eye, target, span, width, height)
    scene.render.filepath = str(file)
    bpy.context.view_layer.update()
    from bpy_extras.object_utils import world_to_camera_view
    for obj in scene.objects:
        if obj.type == "MESH":
            for corner in obj.bound_box:
                p = world_to_camera_view(scene, cam, obj.matrix_world @ Vector(corner))
                if not (0 <= p.x <= 1 and 0 <= p.y <= 1 and .001 < p.z < 1000):
                    raise ValueError("clipped object: "+obj.name)
    bpy.ops.render.render(write_still=True)
    # Omit Blender's per-run timestamps, paths and render times from content IDs.
    raw = file.read_bytes()
    chunks = [raw[:8]]
    offset = 8
    while offset < len(raw):
        length, tag = struct.unpack_from(">I4s", raw, offset)
        end = offset+12+length
        if tag not in (b"tEXt", b"iTXt", b"zTXt", b"tIME"):
            chunks.append(raw[offset:end])
        offset = end
    file.write_bytes(b"".join(chunks))


def load_model(file, row):
    if hashlib.sha256(file.read_bytes()).hexdigest() != row["sha256"]:
        raise ValueError("model digest mismatch")
    old = set(bpy.data.objects)
    if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(file), import_pack_images=True):
        raise ValueError("import failed")
    bpy.context.view_layer.update()
    new = set(bpy.data.objects)-old
    if any(o.type not in ('MESH','EMPTY') for o in new):
        raise ValueError("unsupported object")
    if any(not im.size[0] or not im.has_data for im in bpy.data.images if im.source == 'FILE'):
        raise ValueError("missing image")
    meshes = [(o,o.matrix_world.copy()) for o in new if o.type == 'MESH']
    rot = Matrix.Rotation(math.radians(row["yaw"]),4,'Z')
    for o,matrix in meshes:
        o.parent = None
        o.data = o.data.copy()
        o.data.transform(rot @ matrix)
        o.matrix_world = Matrix.Identity(4)
    for o in new:
        if o.type == 'EMPTY':
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.context.view_layer.update()
    if not meshes:
        raise ValueError("no mesh objects")
    corners = [v for o,_ in meshes for v in o.bound_box]
    lo = Vector(tuple(map(min, zip(*corners))))
    hi = Vector(tuple(map(max, zip(*corners))))
    if min(hi-lo) <= 1e-7 or not all(math.isfinite(x) for x in (*lo,*hi)):
        raise ValueError("degenerate geometry")
    scale = row["height_mm"] / (1000*(hi.z-lo.z))
    shift = Vector((-(lo.x+hi.x)/2, -(lo.y+hi.y)/2,-lo.z))
    for obj,_ in meshes:
        obj.data.transform(Matrix.Scale(scale,4) @ Matrix.Translation(shift))
        obj.data.update()
    return [o for o,_ in meshes], scale, (hi-lo)*scale


def surface(objects, size, kind):
    # Aggregate nearly horizontal, upward faces in 5 mm bands.
    bands = defaultdict(float)
    for obj in objects:
        for face in obj.data.polygons:
            if face.normal.z >= .96 and face.center.z >= size.z*.1:
                bands[round(face.center.z*200)] += face.area
    choices = [(area,h) for h,area in bands.items() if area >= size.x*size.y*.12
               and (kind != "chair" or h/200 < .85*size.z)]
    if not choices:
        return None
    h = max(choices)[1]/200
    # Snap to actual triangles. A hole in the centre must not become an anchor.
    for u,v in [(0,0),(.15,0),(-.15,0),(0,.15),(0,-.15)]:
        hits = []
        for obj in objects:
            hit,p,n,_ = obj.ray_cast((size.x*u,size.y*v,size.z+.01),(0,0,-1))
            if hit:
                hits.append((p.z,n.z))
        if hits:
            top,normal = max(hits)
            if abs(top-h) <= .006 and normal >= .96:
                return [round(f*1000,3) for f in (size.x*u,top,-size.y*v)]
    return None


def inspect(folder, models):
    result = {}
    for key,row in models.items():
        scene = setup()
        objects,scale,size = load_model(folder/(key+".glb"), row)
        anchor = surface(objects,size,row["kind"])
        if row["kind"] in ("table","chair") and not anchor:
            raise ValueError("no usable horizontal surface: "+key)
        result[key] = dict(bounds_mm=[math.ceil(round(v*1000,3)) for v in (size.x,size.z,size.y)],
                           floor_mm=[0,0,0], surface_mm=anchor, scale=scale,
                           triangles=sum(len(o.data.loop_triangles) for o in objects),
                           blender=bpy.app.version_string)
        r = size.length
        picture(scene,(r,1.1*r,2*r),(0,size.z/2,0),r*1.14,folder/(key+".png"),512,512)
    (folder/"metrics.json").write_text(json.dumps(result,allow_nan=False))


def contacts(scene, folder, job):
    from bpy_extras.object_utils import world_to_camera_view
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    up = Vector((0, 0, 1))
    results = {}
    spec = job["spec"]
    for key, probe in job["probes"].items():
        center = world(probe["point_mm"])/1000
        w, d, h = probe["size_mm"]
        issues = set()
        supported = clear = 0
        for i in range(-4, 5):
            for j in range(-4, 5):
                p = center + Vector((i*w/8000, j*d/8000, 0))
                hit, pos, normal, _, obj, _ = scene.ray_cast(deps, p + up*.003, -up, distance=.006)
                if not hit or obj.get("instance_id") != key:
                    issues.add("unsupported")
                elif normal.z < .96 or abs(pos.z-center.z) > .001:
                    issues.add("uneven")
                else:
                    supported += 1
                if scene.ray_cast(deps, p + up*.001, up, distance=h/1000)[0]:
                    issues.add("obstructed")
                else:
                    clear += 1
        results[key] = dict(samples=81, supported=supported, clear=clear,
                            issues=sorted(issues), views={})
    for i, eye in enumerate(spec["eyes"]):
        cam = camera(scene, eye, spec["target"], 2*spec["half_width"], 960, 600)
        direction = cam.matrix_world.to_quaternion() @ -up
        for key, probe in job["probes"].items():
            center = world(probe["point_mm"])/1000
            uv = world_to_camera_view(scene, cam, center)
            pixel = [math.floor(uv.x*960), math.floor((1-uv.y)*600)]
            state = "outside"
            if 0 <= pixel[0] < 960 and 0 <= pixel[1] < 600 and cam.data.clip_start < uv.z < cam.data.clip_end:
                dist = uv.z - cam.data.clip_start
                hit, pos, _, _, obj, _ = scene.ray_cast(deps, center-direction*dist, direction, distance=dist+.002)
                state = ("visible" if hit and obj.get("instance_id") == key and
                         (pos-center).length <= .002 else "occluded")
            results[key]["views"][f"room-{i}.png"] = dict(visibility=state, pixel=pixel)
    (folder/"observations.json").write_text(json.dumps(results, allow_nan=False))


def stage(folder, job):
    scene = setup()
    spec = job["spec"]
    for start,dims,color in job["layout"]["boxes_mm"]:
        mid = [(a+b/2)/1000 for a,b in zip(start,dims)]
        bpy.ops.mesh.primitive_cube_add(size=1,location=world(mid))
        box = bpy.context.object
        box.dimensions = [dims[i]/1000 for i in (0,2,1)]
        m = bpy.data.materials.new("wall")
        m.diffuse_color = [pow(c/255,2.2) for c in bytes.fromhex(color[1:])]+[1]
        box.data.materials.append(m)
    for name, inst in job["layout"]["instances"].items():
        key = inst["asset"]
        objects,_,size = load_model(Path(job["library"])/(key+".glb"), job["models"][key])
        if [math.ceil(round(v*1000,3)) for v in (size.x,size.z,size.y)] != job["models"][key]["bounds_mm"]:
            raise ValueError("reimport bounds changed")
        for obj in objects:
            obj["instance_id"] = name
            obj.location = world(inst["floor_mm"])/1000
    if job["action"] == "contacts":
        return contacts(scene, folder, job)
    for i,eye in enumerate(spec["eyes"]):
        picture(scene,eye,spec["target"],2*spec["half_width"],folder/f"room-{i}.png",960,600)


if __name__ == "__main__":
    root = Path(sys.argv[-1])
    job = json.loads((root/"job.json").read_text())
    if job["action"] == "inspect":
        inspect(root,job["models"])
    else:
        stage(root,job)
