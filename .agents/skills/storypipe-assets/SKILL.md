---
name: storypipe-assets
description: Create, stage, validate, and manage StoryPipe character rigs (SVG and native PNG), turnaround masters, props, backgrounds, and voices without breaking identity locks, anatomical laterality, or approval boundaries.
---

# StoryPipe Assets & Character Rigs

Design drives geometry — never flatten an approved character identity to fit a generic template.

## Supported Rig Formats
- **SVG rigs:** Separate views (`front`, `three_quarter_*`, `profile_*`, `back`), layered eyes/mouths/visemes/poses/clips (e.g. `katulu_rig2`).
- **Native PNG rigs:** `angles.<view>.base: "*.png"` paired with matching transparent RGBA `eyes`/`mouths` overlays or `painted_parts` (e.g. VMD sprites and Katulu `C_hybrid`).
- **Props & sequences:** Static RGBA PNG/SVG props or frame sequences (`start_on_show: true`, `loop: false`, `exposure: 1`, e.g. `fangbank_ui`).
- **Single-rig rule:** One base rig per character; clothing swaps are `outfit` layers, not duplicate rigs.

## Image Generation & Sprite Hygiene
- **Batch limit:** Run **at most 2 `image-generator` calls in parallel** — larger bursts can trigger transient HTTP 503.
- **Background removal:** Generate on a uniform solid chroma-key background (clean green/magenta away from character colors), convert cleanly to RGBA, and visually verify edges on light/dark backgrounds.
- **No crude SVGs** where studio-quality cartoon sprites or plates are expected; check every asset with `read_file` before wiring it into a manifest.
- **No private media in public repos:** Keep raw studio bundles, private renders, and experimental GLBs under `~/storypipe-private/`.

## Turnaround & Identity Locks (Paket 10/10.1/11 Rules)
- **Immutable primary master:** Never overwrite or regenerate a locked approved master file (verify its SHA-256 before assembling turnaround updates).
- **Anatomical laterality (never blind-mirror asymmetric traits):**
  - Resolve ears, earrings, scars, hair parts, badges, and `666` markings from anatomy + azimuth (`ANGLE_CONVENTION.md`), **not** screen-left/screen-right.
  - Example (Katulu's earring on anatomical LEFT): Front = viewer RIGHT · Back = viewer LEFT · Profile L = visible · Profile R = hidden · Back 3/4 R (`225°`) = **never** on near (anat. right) ear.
- **Preferred architecture:** `C_hybrid` (named separable PNG parts + SVG accessory stack) over raw Meshy 3D renders as the series base.
- **Uniform normalization:** Verify identical ground plane, eye height, and head-to-body scale across regenerated turnaround views (record stale `SHA256SUMS` honestly; never overwrite sums without human sign-off).

## Registry & Staging Discipline
- Always add assets via `storypipe assets stage` / `storypipe assets import`, then `storypipe assets index` and `storypipe assets validate`.
- New characters/voices stay `draft` or `candidate` until a human explicitly approves them:
  - **Never** run `storypipe character register --approve --by ...` or `storypipe voice approve --by ...` on your own work.
- Inspect samples (`storypipe character samples`, `storypipe assets contact-sheet`) visually before requesting review.
