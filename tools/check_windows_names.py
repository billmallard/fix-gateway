#!/usr/bin/env python3
"""Is every tracked path checkable-out on Windows?  (TESS6e, AER-7392)

Windows reserves the device names CON, PRN, AUX, NUL, COM0 to COM9 and LPT0
to LPT9 (and COM/LPT with a superscript 1, 2 or 3), in any case, with or
without an extension: `nul.yaml` is the device NUL.  `git checkout` of a tree
holding one fails there with "invalid path".  TESS6 shipped
src/fixgw/config/tessera/com1.yaml and broke every Windows checkout of dev.

A path fails when any of its parts, up to the first dot and with trailing
spaces dropped, is one of those names.

Usage:
    python tools/check_windows_names.py        # the tracked tree; exit 1 on a hit
"""

import re
import subprocess
import sys

_RESERVED = re.compile(r"(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])", re.I)


def reserved(paths):
    """The paths, in order, with a part Windows takes for a device."""
    hits = []
    for path in paths:
        for part in path.split("/"):
            if _RESERVED.fullmatch(part.split(".", 1)[0].rstrip(" ")):
                hits.append(path)
                break
    return hits


def tracked(cwd=None):
    out = subprocess.run(
        ["git", "ls-files", "-z"], capture_output=True, check=True, cwd=cwd
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def main(cwd=None):
    paths = tracked(cwd)
    hits = reserved(paths)
    for path in hits:
        print("::error file={0}::{0}: a Windows reserved device name; "
              "git checkout fails on Windows. Rename it.".format(path))
    if not hits:
        print("No Windows reserved device name in {} tracked paths".format(len(paths)))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
