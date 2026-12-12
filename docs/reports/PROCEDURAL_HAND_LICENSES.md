# Procedural hand — license & provenance review

Reviewed 2026-12-12 against clones of the research targets and StoryPipe’s own tree.  
**Rule:** no code enters StoryPipe without a clear license; unlicensed sources are **clean-room only**.

## Verdicts (short)

| Source | License | Verdict |
|---|---|---|
| [Ozbrett/handhold](https://github.com/Ozbrett/handhold) | **MIT** (LICENSE in repo; `package.json` `"license": "MIT"`) | **May adopt** selected modules **with copyright notice**. Prefer algorithms/ideas in Python over vendoring the whole browser app. |
| [apekshik/procedural-arm-rig](https://github.com/apekshik/procedural-arm-rig) | **No LICENSE file**; no SPDX in README / package; single `index.html` demo | **Do not take source.** Clean-room from public README + observable behaviour only. Boundary documented below. |
| three.js (existing PoC + possible future) | **MIT** (mrdoob/three.js) | Reuse; already in `~/storypipe-private/poc/.../renderer` (`three@0.187.0`). |
| three-mesh-bvh (Handhold dep) | **MIT** | Only if we vendor Handhold-adjacent collision; **not** in this PoC. |
| StoryPipe engine | **MIT** | Own code under `src/storypipe/procedural/`. |
| Katulu SVG assets / series | Private series data | Stay under `~/storypipe-private/`; PoC evidence private. |

## 1. Handhold (MIT) — what to take / leave

**Copyright notice (upstream LICENSE):**  
`Copyright (c) 2026 Handhold contributors` — MIT text requires retention in substantial portions.

### Take (conceptually / selectively)

| Area | Upstream | StoryPipe use |
|---|---|---|
| Grasp search framing | `src/core/grasp/*` (pose wrap, quality, object) | **Ideas:** sample approaches, wrap fingers, score hold vs slip. PoC implements **new Python** in `procedural/grasp.py` — not a TS port. |
| Knuckle-outward close | docs/how-it-works.md | Same behaviour described; independent implementation. |
| Fail reporting | pose/hold checks | Aligns with StoryPipe fail-closed culture. |
| CLI / headless intent | `scripts/handhold.mjs`, docs | Reinforces gated CLI — we do **not** ship Handhold UI. |

### Leave (do not vendor in this PR)

- Unity / Godot / Blender / Unreal exporters and C# / GDScript packages.
- Vite app, sample player GLBs, animation clip generators (swing/fire/reload).
- `three-mesh-bvh` LP friction solver as a hard dependency (optional later with NOTICE).
- Whole-repo submodule.

If/when TypeScript modules are copied, add `NOTICE` / `THIRD_PARTY/handhold` with the MIT license text and file list. **This PoC does not copy Handhold source files.**

## 2. procedural-arm-rig — license status & clean-room boundary

**Finding:** Repository contains `README.md`, `index.html` (~982 lines), `record-server.js`, `preview.jpg`. **No LICENSE, COPYING, or SPDX identifier.** Default copyright remains with the author; redistribution of source is **not** authorized by a public OSS grant.

### Allowed

- Read public README and live demo behaviour.
- Derive a **functional specification** (joint counts, motions, contact policy, thumb timing, coupling, volume-preserving *intent*).
- Implement **original** StoryPipe code that meets that spec.

### Forbidden (without written permission)

- Copying, translating, or lightly rewriting `index.html` / `record-server.js`.
- Extracting SDF meshing, skin-weight painting, or spring/IK routines from that file.
- Shipping their assets or recording server.

### Functional spec derived from public README (clean-room inputs)

1. Skeleton ~38 bones: shoulder, upper, forearm (+ twist spread), hand, 3 bones × fingers/thumb.  
2. Volume-preserving helper bones at bends (half-angle) — **intent** for later mesh; PoC uses capsules.  
3. Analytic shoulder/elbow from hand target; forearm roll within limits.  
4. Finger capsules vs object; knuckle-first close; blocked joints wait.  
5. Fist in two stages; thumb lags; neighbour coupling; relaxed curl toward pinky.  
6. Motions include reach/grab and pick/place.

StoryPipe PoC maps (1)(4)(5)(6) into `hand.py` / `grasp.py` / `motion.py` without reading algorithm bodies from `index.html` for implementation.

## 3. Third-party libraries (PoC & adjacent)

| Library | Version (ref) | License | Where |
|---|---|---|---|
| three | 0.187.0 (private PoC renderer) | MIT | `~/storypipe-private/poc/KATULU_EP001_PoC/renderer` |
| playwright-core | 1.66.0 | Apache-2.0 | same (headless Chromium) |
| cairosvg | (engine dep) | LGPL-3.0 (library) | SVG→PNG in PoC runner |
| pillow / numpy | engine deps | HPND / BSD | raster helpers |
| ffmpeg | system | LGPL/GPL depending on build | optional MP4 encode |

Engine production path dependencies unchanged. PoC adds **no** new PyPI runtime dependency beyond existing StoryPipe deps.

## 4. Provenance statement for `src/storypipe/procedural/`

- Authored for StoryPipe (MIT), 2026.  
- Behavioural inspiration: Handhold MIT docs (acknowledged); procedural-arm-rig **README only**.  
- No files copied from either research tree into this package.  
- Series bottle/hand style tokens (`#302c32`, `#a8b78f`) observed from private Katulu SVGs; geometry from published grip meta (`diameter_px`, viewBox).  
- Shared scene CRS / camera helpers are original StoryPipe (`scene.py`); Three.js (MIT) may consume them later as an **internal** module — not a second app.

## 5. Action if licenses change

- If procedural-arm-rig later publishes MIT/Apache: re-evaluate whether selective adoption beats clean-room; still prefer thin modules over swallowing the demo.  
- If Handhold modules are vendored: add NOTICE + license copy in the same PR; keep Unity/Blender exporters out of the engine.
