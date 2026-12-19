# Procedural hand & object interaction — architecture (PoC)

**Status:** design + isolated PoC only. Tip base on branch `feat/animation-quality-foundation` (verify at commit).  
**Gate:** `storypipe procedural-hand --experimental` — **not** on `produce` / `compose` / `interact`.  
**Scene:** Katulu medicine-bottle grab only. Visual acceptance before any production wiring.  
**GrokBot inbox (SVG capsule, intact):** `~/storypipe-private/evidence-procedural-hand/VISUAL_REVIEW_FOR_GROKBOT/`  
**Three.js compare package:** `~/storypipe-private/evidence-procedural-hand/VISUAL_COMPARE_THREEJS/` (see `PROCEDURAL_HAND_VISUAL_REVIEW_POINTER.md`).

## 1. Inventory — reuse first

| Piece | Path | Role today | PoC reuse |
|---|---|---|---|
| 2-bone IK | `src/storypipe/ik.py` | Analytic arm/leg IK, SVG `R` sign, limits | Keep for **arm** reach after wrist target known; PoC wrist is grasp-driven |
| Part posing / limbs | `src/storypipe/rigmotion.py` | Skeleton joints, poses, walk, hand glyph swaps | Production path stays; PoC does not replace glyph hands |
| Prop verbs | `src/storypipe/interact.py` | `hold` / `release` / `place` / … + grip id | **Contract to extend later** (`hold:…:wrap_M`); PoC mirrors phases only |
| Hand–prop layering | `src/storypipe/compose.py` | `lift_hand_over`, hold-tween occlusion (SPX-20) | Target integration: procedural RGBA/`over` as hand layer |
| Grip metadata | library `props.*.views.*.grips` | `at`, `type`, `class`, `diameter_px`, `over` | Bottle `wrap_M` diameter → cylinder radius |
| render3d job/output | `src/storypipe/render3d.py` | GLB → external renderer → verified PNGs + projected contacts | Optional future: procedural hand as render3d-style layer |
| Private Three.js bridge | `~/storypipe-private/bridge/poc_bridge.py` + `poc/KATULU_EP001_PoC/renderer` | Headless Playwright + three@0.187 toon props | Pattern for optional 3D toon path; **not swallowed wholesale** |
| Timeline | `src/storypipe/timeline.py` | Frame-accurate events | Later: sync procedural clip to word/action anchors |
| Existing 2D hands | `hold_bottle.svg`, grip glyphs | Production truth today | **Kept**; PoC compares, does not delete |

## 2. Module boundaries (grasp | motion | render)

```
┌─────────────┐     ┌──────────────┐     ┌──────────────────┐
│   grasp     │────▶│   motion     │────▶│  render (PoC)    │
│ candidates  │     │ approach…    │     │ SVG cartoon +    │
│ wrap+score  │     │ release      │     │ optional Three   │
│ fail-closed │     │ link/slip    │     │ → PNG / MP4      │
└─────────────┘     └──────────────┘     └──────────────────┘
        ▲                                        │
        │         contracts (later)              ▼
   prop grip meta                     compose hand layer / render3d
```

**Engine package (public, gated):** `src/storypipe/procedural/`

| Module | Responsibility | Non-responsibility |
|---|---|---|
| `hand.py` | Proportions, joint hierarchy, limits, FK, thumb opposition, coupling | Final sculpted mesh assets |
| `object.py` | Bottle cylinder from grip meta / SVG bounds (signed tip distance) | Full mesh BVH |
| `grasp.py` | Approach sampling, knuckle-first wrap, **anatomical gates** (thumb opposition required, palm contact, ≥3 distinct fingers), fail-closed | Timeline, drawing |
| `motion.py` | Phase clip + slip assert | Compose / interact mutation |
| `scene.py` | Shared hybrid CRS, camera ownership, anchors, project() | Full actor hierarchy / produce wiring |
| `svg_render.py` | Katulu stroke/fill via **shared** project(); forearm on wrist (capsule PoC) | Production compose |
| `three_export.py` | Pose JSON for private Three.js consumer (same CRS) | WebGL itself |
| `poc.py` | Headless evidence + SVG package + Three compare package | Produce pipeline |

**Experimental Three.js renderer (in-repo):** `experimental/procedural-hand-three/` — continuous palm/thenar/fingers + bottle in **one** WebGL scene (true depth), flat Katulu toon + outlines; consumes `three_poses.json`. Private checkout under `~/storypipe-private/procedural-hand-three/` remains a mirror for local Playwright browsers; prefer the in-repo module.

## 3. Contract extensions (proposed, not implemented)

Prefer extending existing channels over a parallel IK/animation system:

1. **Prop grip geometry (library):** keep `grips.wrap_M.diameter_px` / `at` / `type`; add optional `collision: {kind: cylinder, …}` for procedural wrap.
2. **Hand mode (actor / performance):** e.g. `hand:procedural` vs glyph `hand_shape` — fail if procedural requested but unsupported.
3. **Events:** keep `prop` verbs; optional `action` coverage items for grasp phases; no new competing `ik_hand` channel.
4. **Visibility / QA:** extend animqa grip checks to measure procedural contact residuals the same way as glyph locks.
5. **render3d-style layer:** verified transparent PNG sequence + projected wrist/grip points for compose.

## 4. Non-goals (PoC and near-term)

- No Blender / external animation app dependency.
- No extra GUI; StoryPipe CLI remains the only agent production interface.
- No main merge / PyPI / EP001 r5 as part of this work.
- No removal of 2D character/hand assets.
- No silent fallback when grasp cannot hold.
- No vendoring of whole Handhold / procedural-arm-rig apps.
- No production `produce` wiring until visual acceptance sign-off.
- **No full engine migration** to a Three.js-first compositor in this milestone.
- **No private hand-only coordinate system** that would block a later shared scene.

## 5. Design targets vs PoC coverage

| Requirement | PoC | Later |
|---|---|---|
| Parametric proportions + joint hierarchy | yes | — |
| Thumb opposition | approx | refine CMC |
| Continuous mesh + skinning + volume correctives | **yes (Three.js PoC)** — procedural skinned tubes + mid-ring swell; SVG path still capsules | Sculpted / Meshy hand bind |
| IK+FK | FK hand; arm IK via existing `ik.py` later | wrist→shoulder |
| Joint limits / coupled fingers | yes | — |
| Object-centric grasp + scoring | yes (cylinder) + anatomical gates | mesh contacts |
| Approach/close/hold/release (+ lift/rotate/place) | yes | timeline sync |
| Both hands | **no** | Handhold-inspired pairs |
| Three.js internal + ortho + toon + transparent | **yes (private renderer)** shared CRS job | engine-internal module + render3d |
| Shared hybrid scene space | **contract + project()** (`scene.py`) + Three consumer | full hierarchy in Three |
| SVG compositor integration | **not wired** | after acceptance |
| Deterministic | yes (tests) | — |

## 6. Shared scene space (hybrid 2D/3D) — design now, migrate later

**Constraint:** Three.js is an **internal StoryPipe module** for a shared hybrid scene. 3D hands must **not** be an isolated special-case with an independent coordinate system. Existing SVG assets and animations keep working; flat 2D elements can sit in the same spatial scene later. This PoC **does not** migrate compose/produce — it only commits to contracts that keep that door open.

### 6.1 Coordinate frame (committed)

| Rule | Choice |
|---|---|
| Schema | `storypipe.scene.shared/0.1-poc` (evidence today; contract bump after acceptance) |
| Handedness / axes | Right-handed: **+X right, +Y up, +Z toward camera (front)** |
| Units | Metres in **world**; SVG art px ↔ world via `camera.px_per_meter` |
| Align with | `render3d` normalisation (+Y up, +Z front) so GLB props and hands share one world |
| SVG art Y | Document/compositor remains +Y **down** only at the **projection/raster** step — not a second world |

Module: `src/storypipe/procedural/scene.py` (`world_from_svg_px`, `project_world_to_svg`, `CameraSpec`, `AnchorRef`).

**Forbidden corner:** a hand-local CRS used only by the procedural renderer that never maps through the shared camera. Grasp wrist/bottle poses are already world (or parent-local under `medicine_bottle` / `wrist`).

### 6.2 Camera ownership

- **One scene camera** (`CameraSpec`: orthographic default for Katulu, explicit eye/target/up, `px_per_meter`).
- Owned by the **scene**, not by the hand PoC or a prop renderer.
- SVG PoC and any Three.js path **must** call the same projection helper (or a bit-identical Three.js port of it).
- View names (`front` / `side` / `q34`) are camera presets on that shared camera, not separate spaces.

### 6.3 Transform hierarchy (target; PoC stubs)

```
scene (world)
├── camera
├── actors… (later: reuse rigmotion joint matrices → world)
│   └── wrist  ←── procedural hand bones (FK local → world via wrist)
│       └── forearm_attach  ←── series SVG forearm (bind, not re-root)
├── props… (medicine_bottle; reusable 3D or SVG-plane)
│   └── grips.wrap_M (library at/diameter → world via prop matrix)
└── flat_2d… (billboards / compose layers in same depth sort)
```

PoC today: wrist + bottle in world; forearm stub parented to wrist via `forearm_attach_anchor`. Actor root / full skeleton world matrices = **stub** (still SVG compose).

### 6.4 SVG forearm attach (no private hand CRS)

- Forearm is **not** drawn in a hand-only pixel space then pasted.
- Stub sleeve uses the **same** `project_world_to_svg` as fingers; `data-scene-parent="wrist"`.
- After acceptance: bind the **existing series forearm drawing** to the wrist world matrix already used by compose joint anchors (SPX-19) — procedural hand replaces glyph fingers, forearm SVG stays.

### 6.5 Grasp / anchors / occlusion in shared space

- Library `grips.wrap_M.at` + `diameter_px` → cylinder in world (`object.py` / `world_from_svg_px`).
- Grasp outputs wrist pose + finger pose in that world; motion keeps a **linked** hand–object offset (slip test).
- Evidence embeds `shared_scene.anchors[]` (`wrist`, `forearm_attach`, `grip_wrap_M`, `bottle_origin`).
- Occlusion: sort by **shared projected depth**; `over` layer after prop — same rule as compose `lift_hand_over` (SPX-20), later applied to Three.js draw order / transparency.

### 6.6 Materials, flat 2D, reusable props

| Topic | Commit now | Stub / later |
|---|---|---|
| Cartoon + outline | Katulu tokens `#302c32` / `#a8b78f` / stroke ~2.5 as the **profile** both paths must match | Unified Three.js toon+outline GLSL |
| Reusable 3D props | Bottle as world prop; render3d GLB path remains valid | Prop library → scene nodes |
| Flat 2D in scene | SVG plane / compose layer conceptually coplanar in depth | Actual Three.js planes + existing animations |
| Timeline | PoC clip phases; production timeline owns time | Unified clock; no second hand timeline |

### 6.7 PoC stubs vs commits (checklist)

**Commits (do not regress):**

- Single world metres, right-handed, +Z front  
- Scene-owned camera + shared `project_*`  
- Grips / wrist / forearm_attach as anchors in world or parent-local  
- Occlusion by shared depth  
- SVG assets remain first-class (reuse, not delete)  
- Three.js stays internal; no extra production app / Blender  

**Stubs (allowed until after acceptance):**

- SVG path still capsules (Three.js is the next visual prototype, private)  
- Forearm sleeve instead of series drawing  
- No produce/compose wiring  
- No full actor hierarchy inside Three.js  
- Procedural tube skin (not a sculpted Meshy hand)  
- Mild volume swell only (not full joint bags)  

## 7. Integration plan **after** visual acceptance

1. Human review of PoC frames/MP4 vs `~/storypipe-private/evidence-0.8.1-rig2/deliverables/S2_*`.
2. Freeze grasp + **shared scene** schemas (`hand_poc/0.1`, `scene.shared/0.1-poc` → contract bump).
3. Internal Three.js module: same camera/anchors; toon+outline; transparent PNG out (render3d job/output).
4. Series: forearm drawing bind to wrist world; retire stub sleeve.
5. Compose: procedural (or Three.js) hand layer with existing `over` occlusion — **still one scene**, not a parallel CRS.
6. Interact: `hold:…:wrap_M` selects procedural wrap when `hand:procedural` set; glyph path unchanged otherwise.
7. Flat SVG props/actors as planes or compose layers under the same depth sort; reusable GLB props via render3d.
8. Replay/compare hashes; pytest + episode smoke; **then** versioned engine release — produce default still gated.

**Still not this milestone:** full compositor migration, EP001 r5, PyPI, main merge.

## 8. How to run the PoC

```bash
cd /path/to/storypipe-aqf
DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib \
  uv run storypipe procedural-hand --experimental --json
# evidence: ~/storypipe-private/evidence-procedural-hand/poc-<utc>/
```

Without `--experimental` the command fails closed (`EXPERIMENTAL_REQUIRED`).
