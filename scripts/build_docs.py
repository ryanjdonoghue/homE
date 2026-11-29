"""Rebuild the generated tables in docs/METHODS.md from the committed result files.

Run: python scripts/build_docs.py --write   (rewrite the tables)
     python scripts/build_docs.py --check   (exit 1 if any table or quoted figure is out of date)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import docs_facts  # noqa: E402


def main() -> int:
    write = "--write" in sys.argv
    stale = []
    for path in (docs_facts.README, docs_facts.METHODS):
        current = path.read_text()
        fresh = docs_facts.render(current)
        if fresh == current:
            continue
        if write:
            path.write_text(fresh)
            print(f"updated {path.name}")
        else:
            stale.append(path.name)
    for name in stale:
        print(f"STALE: {name} has a table or tagged figure that differs from its source (run scripts/build_docs.py --write)")
    if not stale:
        print("docs numbers are up to date")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
