#!/usr/bin/env python3
"""Fails when an installed dependency of chief-of-staff has a license outside the allow list,
is on the blocked list, or is missing from THIRD_PARTY_LICENSES.md. Run in CI."""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement  # ships with the dev extra (pytest)

ALLOWED = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "BSD"}
BLOCKED = {"inbox-zero", "nango", "mautrix", "whatsapp-mcp"}
ALIASES = {"mit license": "MIT", "apache software license": "Apache-2.0", "apache 2.0": "Apache-2.0",
           "apache license 2.0": "Apache-2.0", "bsd license": "BSD", "bsd": "BSD", "mit": "MIT"}
ROOT = "chief-of-staff"


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def closure(root: str) -> list[str]:
    seen, todo = set(), [(root, True)]
    while todo:
        name, is_root = todo.pop()
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue  # not installed here: platform or python-version marker did not apply
        if norm(name) in seen:
            continue
        seen.add(norm(name))
        for req in dist.requires or []:
            r = Requirement(req)
            env = {"extra": "dev"} if is_root else {"extra": ""}
            if r.marker is None or r.marker.evaluate(env):
                todo.append((r.name, False))
    seen.discard(norm(root))
    return sorted(seen)


def licenses(name: str) -> set[str]:
    meta = metadata.metadata(name)
    expr = meta.get("License-Expression")
    if expr:
        return set(re.split(r"\s+(?:OR|AND)\s+", expr.strip("() ")))
    found = set()
    for c in meta.get_all("Classifier") or []:
        if c.startswith("License ::"):
            leaf = c.split("::")[-1].strip()
            found.add(ALIASES.get(leaf.lower(), leaf))
    if not found and meta.get("License"):
        first = meta["License"].strip().splitlines()[0]
        found.add(ALIASES.get(first.lower(), first))
    return found or {"UNKNOWN"}


def main() -> int:
    recorded = Path(__file__).resolve().parent.parent.joinpath("THIRD_PARTY_LICENSES.md").read_text().lower()
    failures = []
    for name in closure(ROOT):
        lic = licenses(name)
        status = "ok"
        if name in BLOCKED:
            status = "BLOCKED"
        elif not lic <= ALLOWED:
            status = "LICENSE NOT ALLOWED"
        elif f"| {name} |" not in recorded:
            status = "MISSING FROM THIRD_PARTY_LICENSES.md"
        print(f"{name:32} {' / '.join(sorted(lic)):28} {status}")
        if status != "ok":
            failures.append(name)
    if failures:
        print(f"\nFAIL: {', '.join(failures)}", file=sys.stderr)
        return 1
    print("\nAll dependency licenses are on the allow list.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
