"""Rig2 character library import package."""
from __future__ import annotations

from .importer import (
    from_katulu_rig2_library as from_katulu_rig2_library,
    import_rig2_library as import_rig2_library,
)
from .schema import (
    DEFAULT_LAYER as DEFAULT_LAYER,
    JOINT_TO_PART as JOINT_TO_PART,
    LEG_PARTS as LEG_PARTS,
    PIVOT_KEY as PIVOT_KEY,
    RIG2_SCHEMA as RIG2_SCHEMA,
    SHARED_SIDE_STEMS as SHARED_SIDE_STEMS,
    VARIANT_STEMS as VARIANT_STEMS,
    VIEW_MAP as VIEW_MAP,
    _inner_markup as _inner_markup,
    _part_aliases as _part_aliases,
    _part_file as _part_file,
    _rewrite_ids as _rewrite_ids,
    _safe_rel as _safe_rel,
    _svg_nonempty as _svg_nonempty,
    load_rig2 as load_rig2,
)
from .skeleton import (
    _hand_anchors as _hand_anchors,
    compose_base_svg as compose_base_svg,
    hands_from_rig2 as hands_from_rig2,
    skeleton_from_rig2 as skeleton_from_rig2,
)
