#!/usr/bin/env python3
"""Check local coursework links and the syntax of the published JSON contract."""

import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")


def main():
    problems = []
    for document in ROOT.rglob("*.md"):
        if ".git" in document.parts:
            continue
        for destination in LINK.findall(document.read_text(encoding="utf-8")):
            if destination.startswith(("http:", "https:", "mailto:", "#")):
                continue
            path = unquote(destination.split("#", 1)[0])
            if path and not (document.parent / path).exists():
                problems.append(f"{document.relative_to(ROOT)}: missing {destination}")
    try:
        json.loads((ROOT / "api/nbd-task.schema.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        problems.append(f"api/nbd-task.schema.json: {error}")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("Coursework links and JSON syntax: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
