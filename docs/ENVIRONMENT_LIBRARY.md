# Environment Library & Scene Production

Layers (instance isolation + reproducible versions):

**Source Asset → Environment Asset → Template → Series Location → Scene Instance → Shot Instance**

## Integration point

Environment production **feeds the existing library `backgrounds` path** used by `compose.py`. It does not invent a parallel episode renderer. Optional GLB/glTF imports land in a **content-addressed local cache** (`<project>/cache/env` and `<project>/cache/environments`); large binaries are never committed to git.

## CLI (agent-first)

```bash
storypipe environment import --provider polyhaven --names metal_office_desk GreenChair_01 --json
storypipe environment build-template --preset office_modern --json
storypipe environment create-location <template_id> <location_id> --json
storypipe environment render <template_id> --camera wide --lighting afternoon --out plate.png --json
storypipe environment e2e-bootstrap --json   # 5 presets, ≥30 plates, Katulu 3-scene plan, HTML review pack
storypipe environments sources --json
storypipe environments search polyhaven chair --json
```

## Sources (CC0 only)

| Adapter | Mode |
|---|---|
| Poly Haven | Live API download (glTF 1k → local pack) |
| Kenney / Quaternius / Poly Pizza / OpenGameArt / itch.io | Catalog + local CC0 attestation import |

Non-CC0 licenses are quarantined (`ENV_LICENSE_BLOCKED`).

## Rendering

1. Attempt `engines/environment-three` (Three.js). Node-canvas lacks WebGL event targets on many hosts.
2. **Fail closed into software soft-raster** (Pillow) so plates remain deterministic and real PNGs are produced without Blender.

Blender headless conversion is optional; absence is `ENV_CONVERT_BLOCKED`, not a silent fake.

## Status vocabulary

`TECHNICAL PASS` / `VISUAL PASS` / `PARTIAL` / `FAIL` / `BLOCKED` / `NOT REVIEWED` / `HUMAN APPROVAL PENDING`

Visual/creative approval is always human. G06 grip/hand work is **out of scope** for this library (`BLOCKED` if asked).

## Taxonomy

`INTERIOR` / `EXTERIOR` / `TRANSPORT` / `SPECIAL` (see `environments.taxonomy`).
