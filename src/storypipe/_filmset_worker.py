"""Blender 4.x worker for static GLB sets. No add-ons beyond glTF are required."""
import json
from pathlib import Path
import runpy
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view

base = runpy.run_path(str(Path(__file__).with_name("_model_worker.py")))
world = base["world"]


def depth_pass(scene, root):
    scene.view_layers[0].use_pass_z = True
    scene.use_nodes = True
    nodes = scene.node_tree.nodes
    link = scene.node_tree.links.new
    nodes.clear()
    render = nodes.new("CompositorNodeRLayers")
    link(render.outputs["Image"], nodes.new("CompositorNodeComposite").inputs[0])
    div = nodes.new("CompositorNodeMath")
    div.operation = "DIVIDE"
    div.inputs[1].default_value = 100
    link(render.outputs["Depth"], div.inputs[0])
    output = nodes.new("CompositorNodeOutputFile")
    output.base_path = str(root)
    output.format.file_format = "PNG"
    output.format.color_mode = "BW"
    output.format.color_depth = "16"
    output.file_slots[0].save_as_render = False
    link(div.outputs[0], output.inputs[0])
    return output.file_slots[0]


def unlit(scene, objects):
    """Opaque glTF base color pass. Preserve base color texture and factor."""
    scene.view_settings.view_transform = 'Standard'
    scene.cycles.max_bounces = 0
    scene.cycles.use_light_tree = False
    seen = set()
    for obj in objects.values():
        for mat in obj.data.materials:
            if not mat or mat.name in seen:
                continue
            seen.add(mat.name)
            tree = mat.node_tree
            output = tree.get_output_node('CYCLES') if tree else None
            if not output or not output.inputs['Surface'].is_linked:
                raise ValueError("expected glTF surface")
            shader = output.inputs['Surface'].links[0].from_node
            if shader.type != 'BSDF_PRINCIPLED':
                raise ValueError("expected Principled glTF material")
            alpha = shader.inputs['Alpha']
            if alpha.is_linked or alpha.default_value < 1:
                raise ValueError("albedo capture expects opaque materials")
            color = shader.inputs['Base Color']
            em = tree.nodes.new('ShaderNodeEmission')
            if color.is_linked:
                tree.links.new(color.links[0].from_socket, em.inputs[0])
            else:
                em.inputs[0].default_value = color.default_value
            tree.links.new(em.outputs[0], output.inputs['Surface'])


def run(root, job):
    scene = base["setup"]()
    config = job["recipe"]
    scene.cycles.samples = config.get("samples", 8)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = config.get("ambient", 1)
    bpy.data.lights[0].energy = config.get("sun", 2.4)
    scene.render.dither_intensity = 0
    scene.camera.data.clip_end = 100
    w, h = config["resolution"]
    depth = depth_pass(scene, root)
    objects = {}
    report = {"models": {}, "frames": [], "blender": bpy.app.version_string}
    for model in job["models"]:
        meshes, scale, size = base["load_model"](root/model["file"], model)
        for obj in meshes:
            obj.location = world(model["offset_mm"])/1000
            objects[obj.name] = obj
        names = sorted(o.name for o in meshes)
        report["models"][model["id"]] = dict(nodes=names, scale=scale,
            dimensions_mm=[round(v*1000, 3) for v in (size.x, size.z, size.y)])
    if config.get("capture") == "albedo":
        unlit(scene, objects)
    walls = set(config.get("cutaway_nodes", []))
    if not walls.issubset(report["models"]["room"]["nodes"]):
        raise ValueError("unknown room wall node")
    for frame in job["frames"]:
        eye, target = world(frame["eye_mm"])/1000, world(frame["target_mm"])/1000
        delta = target-eye
        cam = scene.camera
        cam.location = eye
        cam.rotation_euler = delta.to_track_quat('-Z','Y').to_euler()
        cam.data.type = 'PERSP'
        cam.data.sensor_fit = 'HORIZONTAL'
        cam.data.sensor_width = 36
        cam.data.lens = frame["lens_mm"]
        scene.render.resolution_x, scene.render.resolution_y = w,h
        for name in walls:
            objects[name].hide_set(False)
            objects[name].hide_render = False
        hidden = []
        while True:
            bpy.context.view_layer.update()
            hit, _, _, _, obj, _ = scene.ray_cast(bpy.context.evaluated_depsgraph_get(),
                eye, delta.normalized(), distance=delta.length)
            if not hit or obj.name not in walls:
                break
            if obj.name in hidden:
                raise ValueError("wall still occludes camera")
            hidden.append(obj.name)
            objects[obj.name].hide_set(True)
            objects[obj.name].hide_render = True
        node = frame["key"]
        depth.path = node+"-depth-"
        scene.render.filepath = str(root/(node+"-source.png"))
        marks = {}
        for name, point in config.get("marks_mm", {}).items():
            uv = world_to_camera_view(scene, cam, world(point)/1000)
            marks[name] = [round(uv.x*w,3),round((1-uv.y)*h,3),round(uv.z*1000,3)]
        bpy.ops.render.render(write_still=True)
        report["frames"].append(dict(**frame, hidden=hidden, marks_px_depth_mm=marks))
    (root/"observations.json").write_text(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    root = Path(sys.argv[-1])
    run(root, json.loads((root/"job.json").read_text()))
