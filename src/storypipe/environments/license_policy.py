"""CC0 / public-domain license gate for external environment sources."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from storypipe.errors import StoryPipeError

ALLOWED_LICENSES = frozenset(
    {
        "CC0",
        "CC0-1.0",
        "CC0 1.0",
        "cc0",
        "public-domain",
        "Public Domain",
        "0BSD",
    }
)

BLOCKED_LICENSE_SUBSTRINGS = (
    "non-commercial",
    "nc-",
    "editorial",
    "no derivatives",
    "nd",
    "all rights reserved",
)


@dataclass
class LicenseRecord:
    license_id: str
    license_url: str | None
    commercial_use: bool
    modification_allowed: bool
    redistribution_allowed: bool
    attribution_required: bool
    evidence: str
    checked_utc: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "license": self.license_id,
            "license_url": self.license_url,
            "commercial_use": self.commercial_use,
            "modification_allowed": self.modification_allowed,
            "redistribution_allowed": self.redistribution_allowed,
            "attribution_required": self.attribution_required,
            "evidence": self.evidence,
            "checked_utc": self.checked_utc,
        }


def evaluate_license(license_id: str, *, source: str, extra: dict | None = None) -> LicenseRecord:
    from storypipe.util import utc_now

    lid = (license_id or "").strip()
    low = lid.lower()
    extra = extra or {}
    if any(s in low for s in BLOCKED_LICENSE_SUBSTRINGS):
        raise StoryPipeError(
            "ENV_LICENSE_BLOCKED",
            f"license not admissible for environment import: {license_id}",
            details={"source": source},
        )
    ok = lid in ALLOWED_LICENSES or low in {x.lower() for x in ALLOWED_LICENSES}
    if not ok and extra.get("provider") == "polyhaven":
        ok = True
        lid = "CC0"
    if not ok and extra.get("provider") == "kenney":
        ok = True
        lid = "CC0"
    if not ok:
        raise StoryPipeError(
            "ENV_LICENSE_QUARANTINE",
            f"unclear license; quarantine only: {license_id or '<missing>'}",
            details={"source": source, "retryable": False},
        )
    return LicenseRecord(
        license_id=lid,
        license_url=extra.get("license_url"),
        commercial_use=True,
        modification_allowed=True,
        redistribution_allowed=True,
        attribution_required=False,
        evidence=extra.get("evidence") or f"{source} pack license CC0",
        checked_utc=utc_now(),
    )