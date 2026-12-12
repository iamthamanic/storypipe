# Rig 2.0 → native StoryPipe contract

For GrokBot (series / assets) and GrokBuild (engine). **One** production format remains: episode plan contract v3 + library manifest. `katulu.rig2.rig.v0` and `katulu.rig2.reference_sequence.v2` are **authoring / candidate** packages; they are converted or registered into the native shapes below. No second runtime, no parallel episode schema.

Engine tip this doc matches: branch `feat/animation-quality-foundation` (Draft PR #1). Series tip referenced: `katulu-series` `rig2` @ `154012d` (v2.17.0-candidate).

**SPX ID note:** GrokBot handoff files label joint-follow / hold-tween / outfit-variants as SPX-18/19/20. The engine matrix already uses **SPX-18 = Moving Holds** — see `docs/reports/SPX_STATUS_0.8.1.md` for the remapped matrix IDs **SPX-19 / SPX-20 / SPX-21**.

## Coordinate spaces (series KONSTRUKTION_SPEZ)

| Space | Meaning |
|-------|---------|
| **A** | Asset-local per part SVG |
| **L** | Part-local with pivot |
| **R** | Rig space (default 300×460, ground_y ≈ 434) |
| **W** | Shot world (1 W = 1 R-px at figure scale 1) |
| **P** | Picture pixels at 1080×1920; contact tolerance ≤ 1 px P |

Contacts and locks are evaluated in **W**. Camera is never a parent; pan/zoom is never “foot slide”.

## View names

Native views (capabilities):

`front`, `three_quarter_left`, `three_quarter_right`, `profile_left`, `profile_right`, `back`, `back_three_quarter_left`, `back_three_quarter_right`

Rig2 names map 1:1 (already matching). Register every view that has art under `library/rigs/<rig>/<view>/`.

## Import command

```bash
# Write into the PRIVATE series library (never commit private art into public storypipe)
storypipe import /path/to/katulu_rig2/v2.7.0-candidate/rig2.json \
  --format katulu-rig2-library \
  --rig-id katulu_rig2 \
  -o /path/to/katulu-series/library
```

What it produces:

- `library/rigs/<rig>/<view>/base.svg` — parts wrapped as `<g id="<part>">…</g>` in layer order
- eyes/mouths copied when present; empty placeholders otherwise (preflight will show gaps)
- hand glyphs `hand_<name>.svg`
- `manifest.json` entry: `skeleton.joints`, `ik_chains`, `necks`, `view_combinations`, `grip_anchors_local`, status `candidate`

## Native data structures GrokBot must satisfy

### 1. Joint hierarchy (SPX-01)

```json
"skeleton": {
  "hip": [150, 278],
  "neck": [150, 180],
  "necks": { "front": [150, 180], "three_quarter_right": [...] },
  "joints": {
    "chest": { "part": "chest", "parent": "root", "pivot": { "front": [150, 220] } },
    "neck": { "part": "neck", "parent": "upper", "pivot": { "front": [150, 180] } },
    "head": { "part": "head", "parent": "neck", "pivot": { "front": [150, 150] } },
    "upper_arm_r": { "part": "upper_arm_r", "parent": "upper", "pivot": { "front": [112.7, 202.7] } },
    "fore_arm_r": { "part": "fore_arm_r", "parent": "upper_arm_r", "pivot": { "front": [109.4, 250.1] } },
    "hand_r": { "part": "hand_r", "parent": "fore_arm_r", "pivot": { "front": [114.0, 294.2] } },
    "jaw": { "part": "jaw", "parent": "head", "pivot": { "profile_left": [156, 118] } },
    "earring": { "part": "earring", "parent": "head", "pivot": {...},
                 "secondary": { "driver": "head", "gain": 1.0, "delay": 2, "decay": 3.0, "max_deg": 8 } }
  }
}
```

Rules:

- Every drawable segment is its **own SVG group** with `id` = part name inside the view base.
- Child pivot must sit on the parent end (±0.5 px R) in rest pose.
- Layering is document order in the base (upper arm behind chest, forearm/hand in front when grabbing).

### 2. Analytic 2-bone IK (SPX-02)

```json
"ik_chains": {
  "arm_r": {
    "type": "joints",
    "joints": ["upper_arm_r", "fore_arm_r"],
    "lengths": [47.5, 44.4],
    "root_pivot": { "front": [112.7, 202.7] },
    "pole_default": 1,
    "limits": { "parent": [-160, 160], "child": [0, 145] }
  }
}
```

Pose / clip key:

```json
"ik": { "arm_r": { "target": [218.7, 242.0], "pole": 1, "blend": 1.0 } }
```

Acceptance: residual ≤ 0.01 R-px when reachable; unreachable targets clamp + report; FK/IK blend continuous.

### 3. Jaw (SPX-07a)

Use the **existing** joint channel — no face engine:

```json
"joints": { "jaw": { "jaw_deg": 12 } }
```

`jaw_deg` aliases `rot`. Mouth art is a part/mouth-set swap; fang parts `fang_upper_l` / `fang_upper_r` stay in the mouth SVG.

### 4. Grips (SPX-06)

Prop view:

```json
"grips": {
  "wrap_M": {
    "at": [60, 80],
    "type": "wrap",
    "class": "M",
    "diameter_px": 23,
    "hand_shapes": ["grip_M_closed", "grip_M_contact"],
    "sides": ["right_hand"],
    "rot_range": [-30, 30],
    "over": true
  }
}
```

Hand local anchors (rig `grip_anchors_local` or hand glyph metadata): `grip_center`, `grip_axis`, `diameter`. Classes S/M/L = 9 / 23 / 35 px (±10 %).

Hold: `hold:<actor>:<anchor>:<grip>`. Lock residual is measured **every held frame** in W (not only keys).

### 5. Parent transfer table ↔ hand ↔ table (SPX-05)

Event sequence (example S2):

1. Contact lock hand↔prop while parent = table (`contact` channel + prop still layout/world).
2. `hold:<actor>:<hand>:<grip>` exactly on the grab frame (f37 @ 24 delivery → timeline frame = delivery/2 at 12 fps anim).
3. Carry with grip residual ≤ 1 px P.
4. `place:<x>,<y>` or release on the set-down frame; contact lock again; then open hand.

### 6. Seat surface (SPX-13)

```json
"props": {
  "chair": {
    "views": {
      "front": {
        "path": "props/chair.svg",
        "seat_surface": { "y": 370.5, "x": [104, 196] }
      }
    }
  }
}
```

Contact: `hip@prop:chair:seat` (or butt landmark when authored).

### 7. Bend / foreshorten drawing selection (SPX-17)

```json
"bend_drawings": {
  "shin_r": [
    { "joint": "shin_r", "min_deg": 0, "max_deg": 35, "variant": "flex30" },
    { "joint": "shin_r", "min_deg": 35, "max_deg": 180, "variant": "flex90" }
  ]
}
```

Or per-joint `drawings` tables. Engine picks the variant from the **current frame’s** joint angle (after IK), not from the original shot pose alone.

### 8. Independent head / body views (SPX-07)

Per-frame `view` channel: `head:<view>` / `body:<view>` / `<view>`. Combinations listed in `view_combinations`. Compose evaluates head/body for **each frame’s** resolved view (not only the actor’s initial angle).

### 9. Cut-safe interpolation (SPX-09)

Plan:

```json
"animation": { "cut_policy": "snap", "key_swaps": "at_key" }
```

`snap`: no pose/camera blend across a cut. `at_key`: drawings change on the first frame of a transition.

### 10. Walk / secondary / moving hold

- Walk: `cycles.walk` with `feet` + `plant` (SPX-11); foot slide QA uses planted landmarks in W.
- Secondary: joint `secondary` specs (SPX-10); enable with `animation.secondary: true`.
- Moving hold: only where authored on a key (`moving_hold`) — SPX-18; never idle auto-drift.

### 11. Joint-follow anchors (SPX-19)

```json
"anchors": {
  "right_hand": { "part": "hand_r", "at": { "front": [103.87, 308.84] } }
}
```

`part` may be any `skeleton.joints` name. The authored rest point is transformed by that joint’s posed matrix each frame (plus optional `grip_anchors_local` offset). Do **not** pre-bake world grip points on `upper` as a lasting workaround.

### 12. Hold-tween occlusion (SPX-20)

During `prop_tween_frames`, a held prop stays in the holder’s draw pass; the hand’s `_over` layer is lifted afterward. Joint-rig hand drawings must keep an `id="over"` group (engine renames to `{prefix}_hand_r_over` / `hand_l_over`). Both hands and multiple simultaneous holds are supported.

### 13. Outfit part variants (SPX-21)

```json
"outfits": {
  "suit": {
    "views": {
      "front": {
        "swap": { "chest": "…/suit/front/chest.svg" },
        "variants": {
          "pelvis": { "seated": "…/suit/front/pelvis_seated.svg" },
          "coat_skirt_back": { "seated": "" }
        }
      }
    }
  }
}
```

When a pose asks for `parts.pelvis = "seated"`, the outfit entry wins over shared `rig.parts`. Empty string hides the part (e.g. labcoat skirt under Sakko). One base rig + outfit layers — no second outfit runtime. Keep `costume` on a known `rig.costumes` value; `outfit` is resolved separately.

## Reference sequences → native plans

| Seq | Delivery frames @ 24 fps | Anim frames @ 12 fps | Purpose |
|-----|--------------------------|----------------------|---------|
| S1 | 96 | 48 | Signature hook |
| S2 | 120 | 60 | Grab / hold / place |
| S3 | 156 | 78 | Walk / turn / sit |

Author as episode_plan v3 with one silent line (import WAV of matching duration), one shot, `clip` keys or pose/contact/prop events on `duration_frames`. Prefer `animation.exposure` for ones/twos per channel (SPX-04).

## Validation rules (engine)

- `storypipe contract validate <plan>`
- `storypipe preflight <plan>` — missing part/view/grip/seat → fail closed
- `rigmotion.validate_rig` — joint parents, pivots, ik_chains, jaw_deg, bend tables
- Grip class diameter ±10 % at plan resolve
- animqa grip lock residual across **all** held frames; contact / foot_slide / seat

## What stays with GrokBot (ND blockers)

Engine closes SPX **capability** gaps; production evidence still needs drawings. See series `rig2/workorders/ND_COVERAGE.md` — all ND-01…24 are **partial** candidates. Typical blockers for S1–S3 productive PASS:

- ND-03/04/05 incomplete arm parts on profile/back
- ND-10 walk readability (front/back)
- ND-11 sit lean drawing (S3 f114 FAIL in series report — needs art, not SPX)
- ND-14 release/place hand sequence drawings
- ND-16/20 extreme / smear drawings for hook
- High/low as true drawings (ND-18/19 currently scaled)
- New rigs not yet in the regular library manifest until imported/registered

## Hybrid / render3d

Native path: `project.render3d` + `storypipe.render3d.job/1.0` → RGBA layers with projected pivot/contacts. Shared calibrated camera (fixed px/m, fixed pivot) across phone / counter / chair views is an **asset-agent** constraint on the private Three.js PoC bridge — engine already refuses unvalidated output. No further Meshy generations.

## Status vocabulary

| Label | Meaning |
|-------|---------|
| VERIFIED_FIXTURE | Engine test with generic fixtures |
| VERIFIED_PRODUCTION | Real series package run |
| BLOCKED_EXTERNAL | Waiting on series art / ND |
| IMPLEMENTED | Code present; evidence pending |
