"""G06/G07 gates, gate dispatcher, evidence writer, and aggregate readiness verdict."""
from __future__ import annotations

from .core import _sha256
from typing import Any

import json
from pathlib import Path
from typing import Callable

from ...errors import StoryPipeError
from .checks_early import _load_gate_record, check_g00, check_g01, check_g02
from .checks_g05 import check_g05
from .checks_mid import check_g03, check_g04
from .core import BLOCKING, GATE_IDS, TECHNICAL_READY, GateResult, _blocked, _pass, git_dirty, git_head


def _gc():
    from storypipe.procedural import gate_check as _m
    return _m


def check_g06_mesh_environment() -> GateResult:
    """Technical preflight for mandatory VTK mesh QC (manifest empty HOME must BLOCK, not skip)."""
    from ..spatial_mesh_qc import preflight_mesh_qc_environment

    errs = preflight_mesh_qc_environment()
    if errs:
        return _blocked("g06", *errs, evidence={"check": "mesh_environment"})
    return _pass("g06", evidence={"check": "mesh_environment"}, reasons=["mesh QC environment runnable"])


def check_g06() -> GateResult:
    rec = _load_gate_record("g06")
    if rec:
        return rec
    env = check_g06_mesh_environment()
    if env.status == "BLOCKED":
        return env
    return _blocked(
        "g06",
        "WAITING_HUMAN / independent GrokBot VISUAL PASS required (issue #10); no self-approval",
    )


def check_g07() -> GateResult:
    rec = _load_gate_record("g07")
    if rec:
        return rec
    return _blocked("g07", "production integration blocked until g06 human approval (issue #11)")



ZERO_ARG_CHECKERS: dict[str, Callable[[], GateResult]] = {
    "g01": check_g01,
    "g02": check_g02,
    "g03": check_g03,
    "g04": check_g04,
    "g05": check_g05,
    "g06": check_g06,
    "g07": check_g07,
}

CHECKERS: dict[str, Callable[..., GateResult]] = {
    "g00": check_g00,
    **ZERO_ARG_CHECKERS,
}


def run_gate(gate: str, **kwargs) -> GateResult:
    g = gate.lower().strip()
    if g == "g00":
        return check_g00(**kwargs)
    fn = ZERO_ARG_CHECKERS.get(g)
    if fn is None:
        raise StoryPipeError("GATE_UNKNOWN", f"unknown gate {gate!r}; expected {GATE_IDS}", stage="gate")
    return fn()


def write_gate_result(result: GateResult, *, private: bool = False) -> Path:
    base = (_gc().PRIVATE_EVIDENCE if private else _gc().EVIDENCE_ROOT) / result.gate
    base.mkdir(parents=True, exist_ok=True)
    path = base / "result.json"
    doc = result.to_dict()
    doc["schema"] = "storypipe.hand_integration.gate_result/1.0"
    # Persist package pins as raw_evidence so later loads are not fail-closed as "bare PASS".
    if result.status == "PASS" and result.gate == "g05" and not doc.get("raw_evidence"):
        ev = dict(result.evidence or {})
        if ev.get("zip_sha256") or ev.get("zip_relpath"):
            doc["raw_evidence"] = {
                "zip_relpath": ev.get("zip_relpath"),
                "zip_sha256": ev.get("zip_sha256"),
                "manifest_sha256": ev.get("manifest_sha256"),
            }
            doc["engine_sha"] = ev.get("engine_sha")
    # Never overwrite immutable builder inventory.
    inv = base / "package_inventory.json"
    if inv.is_file() and path.resolve() == inv.resolve():
        path = base / "check_result.json"
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


def aggregate(
    *,
    gates: tuple[str, ...] | None = None,
    mode: str = "ready",
    allow_dirty: bool = False,
) -> dict[str, Any]:
    """Aggregate gate results. Fail closed.

    mode:
      - ``matrix``: report all requested gates, exit 0 only if none FAIL (BLOCKED ok)
      - ``ready``: READY_FOR_REVIEW requires TECHNICAL_READY all PASS; else not ready
      - ``production``: all g00–g07 PASS including human g06
    """
    wanted = gates or GATE_IDS
    results: dict[str, GateResult] = {}
    for g in wanted:
        results[g] = _gc().run_gate(g)

    head = git_head()
    dirty = git_dirty()
    matrix = {g: results[g].to_dict() for g in wanted}

    blocking_reasons: list[str] = []
    if dirty and not allow_dirty and mode in ("ready", "production"):
        blocking_reasons.append("dirty git tree — refuse READY/production")

    def _status_blocks_ready(st: str) -> bool:
        return st in BLOCKING

    ready_ok = True
    for g in TECHNICAL_READY:
        st = results[g].status if g in results else "NOT_IMPLEMENTED"
        if _status_blocks_ready(st):
            ready_ok = False
            blocking_reasons.append(f"{g}={st}")

    prod_ok = ready_ok
    for g in ("g06", "g07"):
        st = results[g].status if g in results else "NOT_IMPLEMENTED"
        if st != "PASS":
            prod_ok = False
            if mode == "production":
                blocking_reasons.append(f"{g}={st}")

    # Reject SKIP anywhere in required set.
    for g, r in results.items():
        if r.status == "SKIP" and g in (TECHNICAL_READY if mode != "production" else GATE_IDS):
            ready_ok = False
            prod_ok = False
            blocking_reasons.append(f"{g}=SKIP (required checks may not skip)")

    if mode == "ready":
        status = "READY_FOR_REVIEW" if ready_ok and not blocking_reasons else "NOT_READY"
        ok = status == "READY_FOR_REVIEW"
    elif mode == "production":
        status = "PRODUCTION_OK" if prod_ok and not blocking_reasons else "NOT_READY"
        ok = status == "PRODUCTION_OK"
    else:
        # matrix: exit non-zero if any FAIL (BLOCKED/NOT_IMPLEMENTED reported but exit 0
        # only when no FAIL — still useful for dashboards)
        any_fail = any(r.status == "FAIL" for r in results.values())
        status = "MATRIX_FAIL" if any_fail else "MATRIX_OK"
        ok = not any_fail

    exit_code = 0 if ok else 1
    return {
        "ok": ok,
        "status": status,
        "mode": mode,
        "engine_sha": head,
        "dirty": dirty,
        "matrix": matrix,
        "blocking_reasons": blocking_reasons,
        "visual_external": "separate — GrokBot/human PASS not implied by technical READY",
        "exit_code": exit_code,
    }


def assert_evidence_record_valid(doc: dict) -> list[str]:
    """Negative-test helper: list violations for a claimed gate evidence doc."""
    errs: list[str] = []
    status = str(doc.get("status") or "").upper()
    if status == "SKIP":
        errs.append("SKIP not allowed for required gate evidence")
    if status == "PASS":
        if not doc.get("raw_evidence") and not doc.get("command") and not doc.get("pytest_nodeids"):
            errs.append("PASS without raw evidence")
        if doc.get("pass_flag_only"):
            errs.append("bare pass_flag_only rejected")
        eng = doc.get("engine_sha")
        if eng and eng != git_head() and doc.get("require_current_head", True):
            # Stale relative to HEAD when require_current_head
            if doc.get("stale_ok"):
                pass
            else:
                # Only error when explicitly marked as claiming current tip
                if doc.get("claims_current_tip"):
                    errs.append(f"stale engine_sha {eng} != HEAD")
        expect_hash = doc.get("artifact_sha256_expected")
        art = doc.get("artifact_path")
        if expect_hash and art:
            p = Path(str(art)).expanduser()
            if not p.is_file():
                errs.append(f"artifact missing: {art}")
            elif _sha256(p) != expect_hash:
                errs.append("artifact sha256 mismatch (stale/manipulated)")
    if "engine_sha_expected" in doc and doc.get("engine_sha") != doc["engine_sha_expected"]:
        errs.append("wrong commit/hash vs expected")
    return errs
