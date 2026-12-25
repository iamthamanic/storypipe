"""0.8 hybrid raster / 3D layers (FR-023 to FR-027): typed raster assets, the render3d adapter contract with a generic
reference renderer, projected grips in the 2D composite, raster foreground layers, screen UI swaps and scale."""
from __future__ import annotations

import io
import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

from test_v03 import _ctx, _shot, _state, add_puppet

REF = Path(__file__).with_name("render3d_ref.py")


def _png(path: Path, size, color, mode="RGBA"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, color).save(path)


def _reindex(root):
    from storypipe.library import Library
    Library(root / "library").write_index()


def _patch(root, fn):
    m = json.loads((root / "library/manifest.json").read_text())
    fn(m)
    (root / "library/manifest.json").write_text(json.dumps(m))
    _reindex(root)


# ------------------------------------------------------------------ FR-023 typed raster assets (SCN-023)
def test_raster_assets_validate_and_unsafe_inputs_fail(project, tmp_path):
    from storypipe.errors import StoryPipeError
    from storypipe.svgsafe import sanitize_text
    lib = project / "library"
    _png(lib / "rasters/box.png", (40, 60), (200, 0, 0, 128))
    _png(lib / "rasters/rgb.png", (40, 60), (200, 0, 0), mode="RGB")
    (lib / "rasters/fake.png").write_bytes(b"GIF89a....")
    _png(tmp_path / "outside.png", (4, 4), (0, 0, 0, 0))
    os.symlink(tmp_path / "outside.png", lib / "rasters/link.png")

    def with_view(spec):
        def f(m):
            m["props"]["box"] = {"views": {"front": spec}}
        return f
    _patch(project, with_view({"raster": "rasters/box.png", "anchor": [20, 30]}))
    from storypipe.library import Library
    e = Library(lib).get("prop/box/front")
    assert e["raster"]["frames"][0]["mode"] == "RGBA" and e["viewBox"] == [0, 0, 40, 60] and e["pivot"] == [20, 30]
    for spec, code in (({"raster": "rasters/rgb.png"}, "RASTER_ALPHA"), ({"raster": "rasters/fake.png"}, "RASTER_INVALID"),
                       ({"raster": "rasters/link.png"}, "UNSAFE_PATH"), ({"raster": "../outside.png"}, "UNSAFE_PATH")):
        with pytest.raises(StoryPipeError) as ex:
            _patch(project, with_view(spec))
        assert ex.value.code == code, spec
    with pytest.raises(StoryPipeError):  # authored SVG still cannot embed images: the sanitizer is not loosened
        sanitize_text('<svg xmlns="http://www.w3.org/2000/svg"><image href="data:image/png;base64,AAAA"/></svg>', "x.svg")


def test_raster_sequence_and_foreground_layer_compose_in_order(project):
    from storypipe.compose import compose_svg
    import cairosvg
    add_puppet(project)
    lib = project / "library"
    for i, c in enumerate([(255, 0, 0, 255), (0, 255, 0, 255)]):
        _png(lib / f"rasters/seq_{i}.png", (60, 60), c)
    fg = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    fg.paste((10, 120, 200, 255), (0, 1500, 1080, 1920))  # a counter across the lower frame
    fg.save(lib / "rasters/counter_fg.png")

    def f(m):
        m["props"]["blink"] = {"views": {"front": {"raster": ["rasters/seq_0.png", "rasters/seq_1.png"], "exposure": 2, "anchor": [30, 30]}}}
        m["backgrounds"]["room"]["views"]["establishing"]["foreground"] = "rasters/counter_fg.png"
    _patch(project, f)
    p, lib_ = _ctx(project)
    sh = {**_shot(), "background": {"id": "room", "view": "establishing"},
          "props": [{"asset_id": "prop/blink/front", "requested": "blink", "layout": {"space": "screen", "at": [100, 100], "scale": 1.0}}]}
    cam = {"zoom": 1.0, "tx": 0, "ty": 0}
    hrefs = [ET.fromstring(compose_svg(sh, {**_state(), "frame": f}, cam, p, lib_)).findall(".//{http://www.w3.org/2000/svg}image")
             for f in range(4)]
    seq = [[i.get("href") for i in h if (i.get("id") or "").startswith("ps")][0] for h in hrefs]
    assert seq[0] == seq[1] != seq[2] == seq[3]  # exposure 2: each image holds two frames
    png = Image.open(io.BytesIO(cairosvg.svg2png(bytestring=compose_svg(sh, {**_state(), "frame": 0}, cam, p, lib_)))).convert("RGB")
    assert png.getpixel((540, 1700)) == (10, 120, 200)  # the foreground counter is drawn over the actor's legs
    assert png.getpixel((100, 100)) == (255, 0, 0) and png.getpixel((540, 1000)) != (10, 120, 200)


# ------------------------------------------------------------------ FR-024 adapter contract (SCN-024)
@pytest.fixture
def glb_project(project):
    sys.path.insert(0, str(REF.parent))
    from render3d_ref import write_box_glb
    (project / "models").mkdir()
    write_box_glb(project / "models/phone.glb")
    pj = json.loads((project / "storypipe.project.json").read_text())
    pj["render3d"] = {"command": [sys.executable, str(REF)], "version": "1", "timeout_s": 60, "env": {}}
    (project / "storypipe.project.json").write_text(json.dumps(pj))
    _png(project / "ui/bank.png", (60, 120), (0, 160, 60, 255))
    ui = Image.new("RGBA", (60, 120), (220, 220, 220, 255))
    ui.paste((255, 0, 255, 255), (0, 0, 12, 12))  # marker in the UI's top-left corner
    ui.save(project / "ui/chat.png")
    return project


def _job(root, **kw):
    from storypipe.render3d import build_job
    args = dict(size=[200, 300], camera={"type": "orthographic", "pixels_per_meter": 1500},
                frames=[{"id": "f0"}, {"id": "f1", "yaw_deg": 30}], normalization={"meters_axis": "y", "meters": 0.15},
                screen={"face": "+z", "rect": {"x0": 0.1, "y0": 0.1, "x1": 0.9, "y1": 0.94}},
                contacts=[{"id": "grip_pt", "pos": [0.5, 0.35, 0.5]}])
    args.update(kw)
    return build_job(root, "models/phone.glb", **args)


def test_job_rejects_unsafe_or_distorting_models(glb_project, tmp_path):
    from storypipe.errors import StoryPipeError
    from storypipe.project import Project
    from storypipe.render3d import run_job
    good = (glb_project / "models/phone.glb").read_bytes()
    jl = int.from_bytes(good[12:16], "little")
    doc = json.loads(good[20:20 + jl])
    doc["images"] = [{"uri": "https://example.com/tex.png"}]
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    rest = good[20 + jl:]
    (glb_project / "models/remote.glb").write_bytes(b"glTF" + (2).to_bytes(4, "little") + (12 + 8 + len(js) + len(rest)).to_bytes(4, "little")
                                                    + len(js).to_bytes(4, "little") + (0x4E4F534A).to_bytes(4, "little") + js + rest)
    (glb_project / "models/not.glb").write_bytes(b"PK\x03\x04 not a glb")
    from storypipe.render3d import build_job
    for rel, code in (("models/remote.glb", "GLB_EXTERNAL_URI"), ("models/not.glb", "GLB_INVALID"), ("../x.glb", "UNSAFE_PATH")):
        with pytest.raises(StoryPipeError) as e:
            build_job(glb_project, rel, size=[64, 64], camera={"type": "orthographic", "pixels_per_meter": 10}, frames=[{"id": "a"}],
                      normalization={})
        assert e.value.code == code
    with pytest.raises(StoryPipeError) as e:  # the old PoC axisScale.x = 0.9448 would distort the phone: not silently
        _job(glb_project, normalization={"meters": 0.15, "axis_scale": [0.9448, 1, 1]})
    assert e.value.code == "GLB_NONUNIFORM_SCALE"
    assert _job(glb_project, normalization={"meters": 0.15, "axis_scale": [0.9448, 1, 1],
                                            "nonuniform_approval": {"by": "ben", "reason": "test"}})["job_sha256"]
    pj = json.loads((glb_project / "storypipe.project.json").read_text())
    pj.pop("render3d")
    (glb_project / "storypipe.project.json").write_text(json.dumps(pj))
    with pytest.raises(StoryPipeError) as e:
        run_job(_job(glb_project), Project.load(glb_project), tmp_path / "o")
    assert e.value.code == "RENDER3D_NOT_CONFIGURED"


def test_renderer_runs_deterministically_and_output_is_validated(glb_project, tmp_path):
    from storypipe.errors import StoryPipeError
    from storypipe.project import Project
    from storypipe.render3d import run_job, validate_output
    P = Project.load(glb_project)
    job = _job(glb_project)
    a, b = run_job(job, P, tmp_path / "a"), run_job(job, P, tmp_path / "b")
    assert [f["sha256"] for f in a["frames"]] == [f["sha256"] for f in b["frames"]]
    assert a["frames"][0]["projected"]["pivot"][:2] == [100.0, 150.0] and a["renderer"]["version"] == "1"
    Image.new("RGBA", (10, 10)).save(tmp_path / "a/f1.png")
    with pytest.raises(StoryPipeError) as e:
        validate_output(tmp_path / "a", job)
    assert e.value.code == "RENDER3D_OUTPUT"
    pj = json.loads((glb_project / "storypipe.project.json").read_text())
    pj["render3d"]["command"] = [sys.executable, "-c", "import sys; sys.exit(3)"]
    (glb_project / "storypipe.project.json").write_text(json.dumps(pj))
    with pytest.raises(StoryPipeError) as e:
        run_job(job, Project.load(glb_project), tmp_path / "c")
    assert e.value.code == "RENDER3D_FAILED"


# ------------------------------------------------------------------ FR-025 / FR-026 projection into the 2D composite (SCN-025/026)
def test_projected_grip_of_a_3d_layer_lands_on_the_hand_per_frame(glb_project, no_ml, tmp_path):
    from storypipe.project import Project
    from storypipe.render3d import import_layer, run_job
    add_puppet(glb_project)
    out = run_job(_job(glb_project), Project.load(glb_project), tmp_path / "r")
    spec = import_layer(out, tmp_path / "r", glb_project / "library", "rasters/phone", "pivot",
                        grips={"palm": ("grip_pt", {"type": "wrap", "sides": ["right_hand"]})}, exposure=6)
    spec["frame_grips"] = [{"palm": f["projected"]["grip_pt"][:2]} for f in out["frames"]]
    _patch(glb_project, lambda m: m["props"].update(phone={"views": {"front": spec}}))
    ep = json.loads((glb_project / "episodes/T01.json").read_text())
    ep["schema_version"] = "3.7"
    ep["cast"]["HOST"].update(rig="puppet", species="human")
    ep["cast"]["HOST"].pop("character", None)
    b = ep["blocks"][0]
    b["lines"][0].pop("pose", None)
    b["lines"][0]["performance"] = "neutral"
    b["props"] = [{"id": "phone", "held_by": {"actor": "h", "anchor": "right_hand", "grip": "palm"}}]
    (glb_project / "episodes/T08.json").write_text(json.dumps(ep))
    from storypipe.produce import Production
    res = Production(glb_project, glb_project / "episodes/T08.json", preview=True).run()
    assert res["status"] == "ok", res.get("error")
    fm = json.loads((Path(res["run"]) / "review/frame_meta.json").read_text())["frames"]
    for f in ("0", "7"):  # frame 0 shows f0, frame 7 the rotated f1 (exposure 6): each with its own projected grip
        lm = fm[f]["landmarks"]
        assert lm["prop:phone"] == pytest.approx(lm["h:right_hand"][:2], abs=0.01)
    used = {a.get("asset_id") or a.get("id") for a in json.loads((Path(res["run"]) / "provenance.json").read_text())["assets_used"]}
    assert "prop/phone/front" in used


# ------------------------------------------------------------------ FR-027 screen UI, views, scale (SCN-027)
def test_screen_ui_swaps_inside_the_screen_only_follows_the_view_and_scale(glb_project, tmp_path):
    import numpy as np
    from storypipe.project import Project
    from storypipe.render3d import run_job
    P = Project.load(glb_project)
    frames = [{"id": "front", "screen_ui": "ui/bank.png"}, {"id": "q34", "yaw_deg": 35, "screen_ui": "ui/bank.png"},
              {"id": "back", "yaw_deg": 180, "screen_ui": "ui/bank.png"}]
    a = run_job(_job(glb_project, frames=frames), P, tmp_path / "a")
    b = run_job(_job(glb_project, frames=[dict(f, screen_ui="ui/chat.png") for f in frames]), P, tmp_path / "b")
    img = lambda d, i: np.asarray(Image.open(tmp_path / d / f"{i}.png"), dtype=np.int16)
    diff_front = np.abs(img("a", "front") - img("b", "front")).max(axis=2) > 0
    assert diff_front.any() and not np.array_equal(img("a", "q34"), img("b", "q34"))
    assert np.array_equal(img("a", "back"), img("b", "back"))  # back view: no UI drawn through the phone
    ys, xs = np.nonzero(diff_front)
    tl = a["frames"][0]["projected"]["screen_tl"]
    assert xs.min() >= tl[0] - 1 and ys.min() >= tl[1] - 1  # changes stay inside the projected screen quad
    marker = img("b", "front")[int(tl[1]) + 3, int(tl[0]) + 3]
    assert list(marker[:3]) == [255, 0, 255]  # UI top-left at the screen's top-left: not mirrored
    run_job(_job(glb_project, normalization={"meters_axis": "y", "meters": 0.15}), P, tmp_path / "s15")
    run_job(_job(glb_project, size=[300, 480], normalization={"meters_axis": "y", "meters": 0.24}), P, tmp_path / "s24")
    hgt = lambda d: (lambda a_: a_[:, :, 3].any(axis=1).sum())(np.asarray(Image.open(tmp_path / d / "f0.png")))
    assert hgt("s24") / hgt("s15") == pytest.approx(0.24 / 0.15, rel=0.03)  # uniform size variant, same proportions
