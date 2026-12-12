# Experimental — procedural hand Three.js renderer

**Status:** gated PoC only. Not wired into `produce` / `compose` / `interact`.  
**Scene contract:** consumes `storypipe.procedural.hand_three/0.1` JSON from
`storypipe.procedural.three_export` (same CRS as `scene.py`).  
**No private series assets** live in this folder — poses + materials come from the engine export.

## Why this exists

The earlier renderer lived only under `~/storypipe-private/procedural-hand-three/`.
This in-repo copy is the **versioned, reproducible** experimental module for Draft PR review.
Private Katulu SVGs / WAVs stay in the private series / evidence trees.

## Run

```bash
cd experimental/procedural-hand-three
npm install
# optional: reuse Playwright browsers from the private Katulu EP001 PoC
export PLAYWRIGHT_BROWSERS_PATH="$HOME/storypipe-private/poc/KATULU_EP001_PoC/renderer/.browsers"
npx playwright install chromium   # if no browsers path

node src/render.mjs \
  --job /path/to/three_poses.json \
  --out /path/to/out \
  --views front,side,q34 \
  --frames keyframes
```

Engine CLI (still gated):

```bash
uv run storypipe procedural-hand --experimental --json
# prefers experimental/procedural-hand-three/src/render.mjs when present
```

## Contract rules

- One shared world CRS (`storypipe.scene.shared/0.1-poc`) — no second hand timeline.
- FK joints from the Python grasp/motion solver are authoritative each frame.
- Produce path unchanged until external visual PASS + human release approval.
