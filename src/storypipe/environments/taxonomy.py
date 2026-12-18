"""Environment taxonomy: INTERIOR / EXTERIOR / TRANSPORT / SPECIAL."""
from __future__ import annotations

from enum import Enum


class TaxonomyClass(str, Enum):
    INTERIOR = "INTERIOR"
    EXTERIOR = "EXTERIOR"
    TRANSPORT = "TRANSPORT"
    SPECIAL = "SPECIAL"


TAXONOMY: dict[str, dict] = {
    TaxonomyClass.INTERIOR.value: {
        "description": "Indoor architectural spaces and rooms",
        "subtypes": [
            "lab", "office", "home", "restaurant", "studio", "casino", "stage", "hq", "corridor", "workshop",
        ],
    },
    TaxonomyClass.EXTERIOR.value: {
        "description": "Outdoor locations and urban/landscape sets",
        "subtypes": ["street", "plaza", "park", "rooftop", "parking", "courtyard"],
    },
    TaxonomyClass.TRANSPORT.value: {
        "description": "Vehicles and transit interiors/exteriors",
        "subtypes": ["car", "bus", "train", "subway", "elevator", "airplane"],
    },
    TaxonomyClass.SPECIAL.value: {
        "description": "Non-diegetic, abstract, or FX-heavy spaces",
        "subtypes": ["void", "dream", "ui_space", "flashback", "title_card"],
    },
}


def validate_taxonomy(taxonomy: str, subtype: str | None = None) -> None:
    from ..errors import StoryPipeError

    if taxonomy not in TAXONOMY:
        raise StoryPipeError("ENV_TAXONOMY", f"unknown taxonomy {taxonomy!r}; expected one of {sorted(TAXONOMY)}")
    if subtype is not None and subtype not in TAXONOMY[taxonomy]["subtypes"]:
        raise StoryPipeError(
            "ENV_TAXONOMY",
            f"subtype {subtype!r} not in {taxonomy}; known={TAXONOMY[taxonomy]['subtypes']}",
        )
