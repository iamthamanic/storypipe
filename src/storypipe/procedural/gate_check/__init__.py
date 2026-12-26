"""Fail-closed hand-integration acceptance gates (PH-G00 … PH-G07)."""
from __future__ import annotations

from .checks_early import _load_gate_record as _load_gate_record, check_g00 as check_g00, check_g01 as check_g01, check_g02 as check_g02
from .checks_g05 import check_g05 as check_g05
from .checks_mid import check_g03 as check_g03, check_g04 as check_g04
from .core import (
    BASELINE_PATH as BASELINE_PATH, BLOCKING as BLOCKING, EVIDENCE_ROOT as EVIDENCE_ROOT,
    GATE_IDS as GATE_IDS, INVENTORY_STATUSES as INVENTORY_STATUSES, PRIVATE_EVIDENCE as PRIVATE_EVIDENCE,
    REPO as REPO, TECHNICAL_READY as TECHNICAL_READY, VALID_STATUSES as VALID_STATUSES,
    _PRIVATE_EVIDENCE_DEFAULT as _PRIVATE_EVIDENCE_DEFAULT, _PUBLIC_EVIDENCE_DEFAULT as _PUBLIC_EVIDENCE_DEFAULT,
    GateResult as GateResult, _blocked as _blocked, _fail as _fail, _not_impl as _not_impl,
    _pass as _pass, _private_evidence_root as _private_evidence_root, _sha256 as _sha256,
    default_grip_first_bundle as default_grip_first_bundle, detect_pose_position_drop as detect_pose_position_drop,
    detect_prop_mesh_mismatch as detect_prop_mesh_mismatch, git_dirty as git_dirty, git_head as git_head,
    load_baseline as load_baseline, verify_asset_pins as verify_asset_pins, verify_private_phr03 as verify_private_phr03,
)
from .g05_media import (
    _g05_record_dirs as _g05_record_dirs, _is_bare_pass_record as _is_bare_pass_record,
    _resolve_package_zip as _resolve_package_zip, _select_g05_record as _select_g05_record,
)
from .runner import (
    CHECKERS as CHECKERS,
    ZERO_ARG_CHECKERS as ZERO_ARG_CHECKERS, aggregate as aggregate,
    assert_evidence_record_valid as assert_evidence_record_valid,
    check_g06 as check_g06, check_g06_mesh_environment as check_g06_mesh_environment,
    check_g07 as check_g07, run_gate as run_gate, write_gate_result as write_gate_result,
)
