"""Manual ZIP import (Kenney / itch.io drops placed by operator)."""
from __future__ import annotations

import zipfile
from pathlib import Path

from storypipe.environments.license_policy import evaluate_license
from storypipe.errors import StoryPipeError


class ManualZipAdapter:
    provider = "manual_zip"

    def import_zip(
        self,
        zip_path: Path,
        *,
        source_id: str,
        license_id: str = "CC0",
        source_url: str | None = None,
        declared_license_evidence: str | None = None,
    ) -> dict:
        zp = Path(zip_path)
        if not zp.is_file():
            raise StoryPipeError("ENV_IMPORT_MISSING", f"zip not found: {zp}")
        lic = evaluate_license(
            license_id,
            source=source_id,
            extra={"provider": "kenney", "evidence": declared_license_evidence or "operator-declared CC0 pack"},
        )
        meshes: list[dict] = []
        with zipfile.ZipFile(zp) as zf:
            for name in zf.namelist():
                low = name.lower()
                if ".." in name or name.startswith("/"):
                    raise StoryPipeError("ENV_IMPORT_UNSAFE", f"unsafe zip entry: {name}")
                if low.endswith((".glb", ".gltf", ".obj", ".fbx")):
                    meshes.append({"path_in_zip": name, "bytes": zf.read(name)})
        if not meshes:
            raise StoryPipeError("ENV_IMPORT_EMPTY", "zip contains no mesh formats")
        return {
            "source_id": source_id,
            "provider": self.provider,
            "original_name": zp.name,
            "source_url": source_url or str(zp),
            "license": lic.to_dict(),
            "meshes": meshes,
        }