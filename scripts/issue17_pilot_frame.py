#!/usr/bin/env python3
"""Write compose+raster evidence for opt-in cel_sleeve_hose (puppet pilot rig, not Katulu HD)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for sub in ("src", "tests"):
    p = str(REPO / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

if sys.platform == "darwin" and not os.environ.get("DYLD_FALLBACK_LIBRARY_PATH"):
    os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = "/opt/homebrew/lib"

from test_v03 import _ctx, _shot, _state, add_puppet  # noqa: E402

from storypipe.compose import camera, compose_svg  # noqa: E402


def main() -> int:
    import tempfile

    out_dir = REPO / ".qa" / "evidence" / "issue17"
    out_dir.mkdir(parents=True, exist_ok=True)
    svg_out = out_dir / "cel_sleeve_hose_puppet_compose.svg"
    png_out = out_dir / "cel_sleeve_hose_puppet_frame.png"
    meta_out = out_dir / "cel_sleeve_hose_pilot_meta.json"

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "series"
        from conftest import make_project

        make_project(root)
        add_puppet(root)
        m = json.loads((root / "library" / "manifest.json").read_text())
        limb = m["rigs"]["puppet"]["skeleton"]["limbs"]["left_arm"]
        limb["cel_sleeve_hose"] = {"w_sh": 8.8, "w_wr": 6.7, "fill": "#556e76", "stroke": "#302c32"}
        m["rigs"]["puppet"].setdefault("cel", {})["sleeve_hose_defaults"] = {
            "fill": "#556e76",
            "stroke": "#302c32",
            "stroke_width": 2.5,
        }
        (root / "library" / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
        from storypipe.library import Library

        Library(root / "library").write_index()
        p, lib = _ctx(root)
        shot = _shot()
        shot["actors"][0]["pose"] = "point_up"
        st = _state(pose={"from": "neutral", "to": "point_up", "w": 1.0})
        svg = compose_svg(shot, st, camera(shot, p, lib), p, lib, None)
        text = svg.decode() if isinstance(svg, bytes) else svg
        svg_out.write_text(text, encoding="utf-8")
        assert 'data-cel="sleeve_hose"' in text
        import cairosvg

        cairosvg.svg2png(bytestring=svg_out.read_bytes(), write_to=str(png_out), output_width=540, output_height=960)
    meta_out.write_text(
        json.dumps(
            {
                "schema": "storypipe.cel_sleeve_hose_pilot/1",
                "rig": "puppet",
                "production_katulu_hd": "default_off",
                "compose_evidence": str(svg_out.relative_to(REPO)),
                "frame_png": str(png_out.relative_to(REPO)),
                "opt_in": "skeleton.limbs.left_arm.cel_sleeve_hose",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(png_out)
    return 0


if __name__ == "__main__":
  raise SystemExit(main())