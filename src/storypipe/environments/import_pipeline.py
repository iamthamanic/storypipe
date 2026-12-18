"""Import pipelines into EnvironmentStore (Poly Haven + manual zip)."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from ..errors import StoryPipeError
from ..util import check_id, utc_now
from .license import assert_cc0
from .sources.polyhaven import PolyHavenAdapter
from .store import EnvironmentStore


def _asset_id_ph(name: str) -> str:
    aid = f"env_ph_{name.lower()}"
    check_id(aid, "asset_id")
    return aid


def import_polyhaven_models(store: EnvironmentStore, names: list[str], *, resolution: str = "1k") -> dict:
    adapter = PolyHavenAdapter()
    dest_root = store.cache.root / "downloads" / "polyhaven"
    imported: list[str] = []
    errors: list[dict] = []
    for name in names:
        aid = _asset_id_ph(name)
        try:
            fetched = adapter.fetch(name, dest_root, resolution=resolution)
            glb = Path(fetched["primary_path"])
            if not glb.is_file():
                raise StoryPipeError("ENV_IMPORT", f"missing glb after fetch: {glb}")
            bundle = store.bundle_dir_for("polyhaven", name)
            shutil.copy2(glb, bundle / glb.name)
            cas = store.cache.put_file(glb, meta={
                "source_key": f"polyhaven:{name}",
                "license": fetched["license"],
                "mime": "model/gltf-binary",
            })
            store.cache.link_source(f"polyhaven:{name}", cas["sha256"])
            rel_bundle = str(bundle.relative_to(store.project.root))
            rel_blob = (bundle / glb.name).name
            store.put_asset({
                "id": aid,
                "source": "polyhaven",
                "source_asset_id": name,
                "resolution": resolution,
                "bundle_dir": rel_bundle,
                "blob_path": rel_blob,
                "cas_sha256": cas["sha256"],
                "license": fetched["license"],
                "status": "imported",
                "technical_status": "TECHNICAL PASS",
                "fetched_utc": utc_now(),
            })
            imported.append(aid)
        except StoryPipeError as e:
            errors.append({"asset": name, "code": e.code, "message": e.message})
        except Exception as e:
            errors.append({"asset": name, "code": "ENV_IMPORT", "message": str(e)})
    store._flush_registry()
    return {"assets": imported, "errors": errors, "count": len(imported)}


def import_manual_zip(
    store: EnvironmentStore,
    path: Path,
    *,
    source_id: str,
    license_id: str = "CC0",
) -> dict:
    path = Path(path)
    if not path.is_file():
        raise StoryPipeError("ENV_IMPORT", f"zip missing: {path}")
    assert_cc0({"license": license_id}, context=source_id)
    work = store.cache.root / "work" / f"zip_{path.stem}"
    work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as zf:
        zf.extractall(work)
    glbs = list(work.rglob("*.glb"))
    if not glbs:
        raise StoryPipeError("ENV_IMPORT", "zip has no .glb files")
    imported = []
    for i, glb in enumerate(sorted(glbs)[:20]):
        aid = f"{source_id}_{i}_{glb.stem}"[:90]
        check_id(aid, "asset_id")
        bundle = store.bundle_dir_for(source_id, glb.stem)
        dest = bundle / glb.name
        shutil.copy2(glb, dest)
        cas = store.cache.put_file(dest, meta={"source_key": f"{source_id}:{glb.stem}", "license": {"license": license_id}})
        store.put_asset({
            "id": aid,
            "source": source_id,
            "source_asset_id": glb.stem,
            "bundle_dir": str(bundle.relative_to(store.project.root)),
            "blob_path": glb.name,
            "cas_sha256": cas["sha256"],
            "license": {"license": license_id, "source": source_id},
            "status": "imported",
            "technical_status": "TECHNICAL PASS",
        })
        imported.append(aid)
    store._flush_registry()
    return {"assets": imported, "count": len(imported), "source_id": source_id}
