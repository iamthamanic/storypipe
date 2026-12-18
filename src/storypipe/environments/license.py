"""Strict CC0-only licensing for environment source assets.

Non-CC0 licenses are quarantined. Attribution is recorded for provenance even though CC0
does not require it.
"""
from __future__ import annotations

import re
from typing import Any

from ..errors import StoryPipeError

ALLOWED_LICENSES = frozenset({
    "CC0",
    "CC0-1.0",
    "CC0 1.0",
    "PUBLIC DOMAIN",
    "PUBLIC-DOMAIN",
    "PD",
})

# Explicitly rejected even if a source page is ambiguous.
REJECTED_LICENSE_MARKERS = (
    "CC-BY", "CC BY", "CC-BY-SA", "CC BY-SA", "CC-BY-NC", "GPL", "LGPL", "MIT ",
    "Apache", "proprietary", "all rights reserved", "royalty", "commercial only",
)


def normalize_license(raw: str | None) -> str:
    if not raw:
        raise StoryPipeError("ENV_LICENSE", "missing license field")
    s = re.sub(r"\s+", " ", str(raw).strip().upper())
    s = s.replace("CREATIVE COMMONS ZERO", "CC0").replace("CC0-1.0 UNIVERSAL", "CC0-1.0")
    if s in ALLOWED_LICENSES or s.startswith("CC0"):
        return "CC0-1.0"
    raise StoryPipeError("ENV_LICENSE", f"license not CC0: {raw!r}")


def assert_cc0(meta: dict[str, Any], *, context: str = "asset") -> str:
    lic = normalize_license(meta.get("license") or meta.get("licence"))
    blob = " ".join(str(meta.get(k, "")) for k in ("license", "licence", "notes", "terms", "spdx")).lower()
    for marker in REJECTED_LICENSE_MARKERS:
        if marker.lower() in blob and "cc0" not in blob:
            raise StoryPipeError("ENV_LICENSE", f"{context}: rejected marker {marker!r} in metadata")
    return lic


def license_record(*, source: str, license: str, author: str | None = None, url: str | None = None,
                   spdx: str = "CC0-1.0", notes: str | None = None) -> dict:
    lic = normalize_license(license)
    return {
        "license": lic,
        "spdx": spdx if lic.startswith("CC0") else lic,
        "source": source,
        "author": author,
        "url": url,
        "notes": notes,
        "policy": "CC0-only; non-CC0 quarantined",
    }
