#!/usr/bin/env python3
"""Bump netwatcher version in netwatcher/__init__.py.

Usage:
  python scripts/bump_version.py [patch|minor|major] [--set X.Y.Z]
  Default is patch.

Examples:
  python scripts/bump_version.py patch      # 1.7.0 -> 1.7.1
  python scripts/bump_version.py minor      # 1.7.1 -> 1.8.0
  python scripts/bump_version.py --set 2.0.0
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

INIT = Path(__file__).parent.parent / "netwatcher" / "__init__.py"
VERSION_RE = re.compile(r'__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"')

def parse_args() -> tuple[str, str | None]:
    bump = "patch"
    set_ver = None
    for a in sys.argv[1:]:
        if a == "--set" or a.startswith("--set="):
            if "=" in a:
                set_ver = a.split("=", 1)[1]
            else:
                # next arg is value
                idx = sys.argv.index(a)
                if idx + 1 < len(sys.argv):
                    set_ver = sys.argv[idx + 1]
            break
        elif a in ("patch", "minor", "major"):
            bump = a
    # handle --set X.Y.Z positional
    if "--set" in sys.argv:
        idx = sys.argv.index("--set")
        if idx + 1 < len(sys.argv) and sys.argv[idx + 1] not in ("patch","minor","major"):
            set_ver = sys.argv[idx + 1]
    return bump, set_ver

def main() -> int:
    bump, set_ver = parse_args()
    text = INIT.read_text(encoding="utf-8")
    m = VERSION_RE.search(text)
    if not m:
        print(f"Version pattern not found in {INIT}", file=sys.stderr)
        return 1
    major, minor, patch = map(int, m.groups())
    old = f"{major}.{minor}.{patch}"
    if set_ver:
        if not re.match(r"^\d+\.\d+\.\d+$", set_ver):
            print(f"Invalid --set version: {set_ver}", file=sys.stderr)
            return 1
        new = set_ver
    else:
        if bump == "major":
            new = f"{major+1}.0.0"
        elif bump == "minor":
            new = f"{major}.{minor+1}.0"
        else:
            new = f"{major}.{minor}.{patch+1}"
    new_text = VERSION_RE.sub(f'__version__ = "{new}"', text)
    INIT.write_text(new_text, encoding="utf-8")
    print(f"{old} -> {new}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
