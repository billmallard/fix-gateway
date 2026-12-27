"""AER-9149 bench session (copied from aer-7760-tessera-nav-bench): rewrite the `pages:` block of the live
connections/tessera.yaml, keeping every other line (the bench's port).

    python3 pages.py LIVE shipped SHIPPED   # the shipped seven-page rail
    python3 pages.py LIVE nav               # the NAV page alone

Writes LIVE.new and checks it parses; session.sh moves it into place."""
import sys

import yaml


def block(lines):
    i = next(n for n, l in enumerate(lines) if l.startswith("  pages:"))
    j = i + 1
    while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
        j += 1
    return i + 1, j


live = sys.argv[1]
lines = open(live).read().split("\n")
i, j = block(lines)
if sys.argv[2] == "shipped":
    src = open(sys.argv[3]).read().split("\n")
    a, b = block(src)
    lines[i:j] = src[a:b]
else:
    lines[i:j] = ["    - file: tessera/nav.yaml  # AER-9149 bench run: the NAV page alone"]
open(live + ".new", "w").write("\n".join(lines))
yaml.safe_load(open(live + ".new"))
