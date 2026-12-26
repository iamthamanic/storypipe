"""Structural Protocol for skinned WebXR hand models used by procedural fitting."""
from __future__ import annotations

from typing import Protocol

import numpy as np


class SkinnedHand(Protocol):
    """Minimal interface exposed by experimental ``g02b_retarget_cup.SkinnedHand``."""

    W: np.ndarray
    J: np.ndarray
    pos: np.ndarray
    idx: np.ndarray
    nodes: list[dict[str, object]]
    joints: list[int]
    name: dict[str, int]
    par: list[int]
    ibm: list[np.ndarray]

    def skin(
        self,
        loc: dict[str, dict[str, list[float]]],
    ) -> tuple[np.ndarray, list[np.ndarray]]: ...
