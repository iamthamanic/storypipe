# Experimental — procedural hand Three.js renderer

**Status:** gated PoC only. Not wired into `produce` / `compose` / `interact`.  
**Scene contract:** consumes `storypipe.procedural.hand_three/0.2` JSON from
`storypipe.procedural.three_export` (same CRS as `scene.py`).  
**Hand authority:** validated Handhold v3 pose + skinned WebXR GLB (MIT).  
**No private series assets** — only pinned MIT WebXR hands, calibrated prop GLB, and grip poses under `assets/`.

## Why this exists

Replaces the primitive capsule/tube hand with a real SkinnedMesh. Camera is fixed
per test view (does not track the hand). Full `--frames all` sequences are required
for acceptance; keyframe-only is not enough.

## Run

```bash
cd experimental/procedural-hand-three
npm install
export E2E_CHANNEL=chrome

node src/render.mjs \
  --job /path/to/three_poses.json \
  --out /path/to/out \
  --views front,side,q34 \
  --frames all
```

Engine CLI (still gated):

```bash
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib \
  uv run storypipe procedural-hand --experimental --json
```

## Contract rules

- One shared world CRS (`storypipe.scene.shared/0.1-poc`) — no second hand timeline.
- Handhold pose bone locals are authoritative; Python grasp does not overwrite them.
- Transform while linked: `T_world_prop = T_world_handBone @ T_handBone_prop`.
- Produce path unchanged until external visual PASS + human release approval.
- See `.qa/design/storypipe-hand-integration.md`.
