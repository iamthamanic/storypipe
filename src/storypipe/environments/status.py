"""Review / gate status vocabulary for environment & scene production."""
from __future__ import annotations

from enum import Enum


class ReviewStatus(str, Enum):
    TECHNICAL_PASS = "TECHNICAL PASS"
    VISUAL_PASS = "VISUAL PASS"
    PARTIAL = "PARTIAL"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    NOT_REVIEWED = "NOT REVIEWED"
    HUMAN_APPROVAL_PENDING = "HUMAN APPROVAL PENDING"


STATUS_VOCABULARY = {s.value: s.name for s in ReviewStatus}


def normalize_status(value: str) -> str:
    from ..errors import StoryPipeError

    v = (value or "").strip().upper()
    # accept enum names or display values
    for s in ReviewStatus:
        if v == s.name or v == s.value.upper():
            return s.value
    raise StoryPipeError("ENV_STATUS", f"unknown status {value!r}; allowed={sorted(STATUS_VOCABULARY)}")
