#!/usr/bin/env bash
# Stamp the git commit into the package, build sdist+wheel with uv, verify with twine, then remove the stamp.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -n "$(git status --porcelain)" ]; then echo "refusing to build from a dirty tree" >&2; exit 1; fi
commit=$(git rev-parse HEAD)
cat > src/storypipe/_build_info.py <<EOF
GIT_COMMIT = "$commit"
GIT_DIRTY = False
BUILT_UTC = "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
UV_LOCK_SHA256 = "$(sha256sum uv.lock | cut -d' ' -f1)"
GIT_TAG = "$(git describe --tags --exact-match 2>/dev/null || echo untagged)"
EOF
trap 'rm -f src/storypipe/_build_info.py' EXIT
rm -rf dist
uv build
uv run --locked twine check --strict dist/*
(cd dist && sha256sum * > SHA256SUMS)
cat dist/SHA256SUMS
