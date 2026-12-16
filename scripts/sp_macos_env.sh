#!/usr/bin/env bash
# macOS: cairocffi loads libcairo from Homebrew when not on the default dyld path.
set -euo pipefail
if [[ "$(uname -s)" == "Darwin" ]]; then
  export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib${DYLD_FALLBACK_LIBRARY_PATH:+:$DYLD_FALLBACK_LIBRARY_PATH}"
fi
exec "$@"