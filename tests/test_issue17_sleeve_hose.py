"""Issue #17 — continuous sleeve hose geometry (cleanroom, no produce)."""
from __future__ import annotations

import math

from storypipe.cel.sleeve_hose import polygon_area, sleeve_hose_polygon


def test_sleeve_hose_executive_front_left():
    poly = sleeve_hose_polygon((120, 180), (95, 230), (88, 275), 8.8, 6.7)
    closed = math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 25.0
    assert len(poly) >= 18
    assert polygon_area(poly) > 80.0
    assert closed


def test_sleeve_hose_corpulent_3q_right():
    poly = sleeve_hose_polygon((200, 175), (215, 225), (220, 270), 10.2, 7.8)
    closed = math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 25.0
    assert len(poly) >= 18
    assert polygon_area(poly) > 80.0
    assert closed