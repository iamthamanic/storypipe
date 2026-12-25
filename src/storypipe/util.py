import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .errors import StoryPipeError

SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def sha_json(obj) -> str:
    return sha_bytes(canonical(obj))


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def load_json(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise StoryPipeError("UNREADABLE_JSON", f"cannot read {p}: {e}")


def dump_json(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def atomic_write(p: Path, data: bytes | str):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
    os.replace(tmp, p)


def save_json(p: Path, obj):
    atomic_write(p, dump_json(obj))


def inside(root: Path, rel: str | Path, what="path", *, root_resolved: Path | None = None) -> Path:
    """Resolve rel under root; reject absolute paths and traversal."""
    rel = Path(rel)
    if rel.is_absolute() or ".." in rel.parts:
        raise StoryPipeError("UNSAFE_PATH", f"{what} must be relative without '..': {rel}")
    rr = root_resolved if root_resolved is not None else Path(root).resolve()
    p = (rr / rel).resolve()
    if not p.is_relative_to(rr):
        raise StoryPipeError("UNSAFE_PATH", f"{what} escapes {root}: {rel}")
    return p


def check_id(value: str, what="id"):
    if not isinstance(value, str) or not SAFE_ID.match(value):
        raise StoryPipeError("UNSAFE_ID", f"invalid {what}: {value!r}")
    return value


def file_record(p: Path, root: Path | None = None) -> dict:
    p = Path(p)
    rec = {"path": str(p.relative_to(root)) if root and p.is_relative_to(root) else str(p)}
    if p.is_file():
        rec.update(sha256=sha_file(p), bytes=p.stat().st_size)
    return rec


def schema_major(version) -> int:
    m = re.match(r"^(\d+)(?:\.|-|$)", str(version))
    if not m:
        raise StoryPipeError("SCHEMA_VERSION", f"unparseable schema_version {version!r}")
    return int(m.group(1))


def require_major(doc: dict, supported: set[int], what: str):
    v = doc.get("schema_version")
    if v is None:
        raise StoryPipeError("SCHEMA_VERSION", f"{what}: missing schema_version")
    if schema_major(v) not in supported:
        raise StoryPipeError("SCHEMA_VERSION", f"{what}: unsupported major schema_version {v!r} (supported majors: {sorted(supported)})")
    return v
