"""Fail CI if any Python file under --root exceeds --max lines."""
from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max", type=int, default=300, dest="max_loc", help="Maximum allowed lines per .py file")
    parser.add_argument("--root", type=Path, default=Path("src/storypipe"), help="Root directory to scan")
    args = parser.parse_args()

    root = args.root
    if not root.is_dir():
        print(f"max_loc_check: root directory not found: {root}")
        return 2

    files = sorted(root.rglob("*.py"))
    offenders: list[tuple[int, Path]] = []
    max_seen = 0
    max_file: Path | None = None
    for path in files:
        loc = len(path.read_text(encoding="utf-8").splitlines())
        if loc > max_seen:
            max_seen = loc
            max_file = path
        if loc > args.max_loc:
            offenders.append((loc, path))

    if offenders:
        print(f"FAIL: {len(offenders)} file(s) exceed {args.max_loc} LOC under {root}:")
        for loc, path in sorted(offenders, key=lambda x: (-x[0], str(x[1]))):
            print(f"  {loc:4d}  {path}")
        return 1

    top = f" ({max_file})" if max_file else ""
    print(f"PASS: {len(files)} Python file(s) under {root}, 0 > {args.max_loc} LOC (max {max_seen} LOC{top})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
