"""The recorder's files on disk: the one definition of their layout.

The recorder writes through this module, the ``--playback-start-time`` lookup
reads through it, and anything that lists the recordings (the aircraft's web
page, WEB2) should call :func:`list_segments` rather than walk the tree itself.

A segment is one JSON-lines file in the format ``data_playback`` reads: a
header line, a snapshot of every recorded key, then the keys that changed in
each interval.  The gateway opens segment 000 when it starts, and a new one at
each hour and whenever the open one passes its size limit::

    <root>/YYYY/MM/DD/YYYY-MM-DD.HH-MM-SS.NNN.json

named by the local time it opened and its index within that gateway run, so
the names sort by time and index 000 marks a gateway start.  Two segments
opened in the same second with the same index (a clock stepped back) get a
``-N`` suffix before ``.json``.  When raw CAN-FIX frame capture is on, the
frames received while a segment was open sit beside it as ``<stem>.can`` in
candump log format.

Hourly files from before segments, ``YYYY-MM-DD.HH.json``, are still listed,
as opening on the hour, so they replay and count against the disk cap.
"""

import datetime
import os
import re
from dataclasses import dataclass
from typing import Optional

SEGMENT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})\.(\d{2}-\d{2}-\d{2})\.(\d{3})(?:-(\d+))?\.json$"
)
LEGACY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(\d{2})\.json$")
FRAMES_SUFFIX = ".can"


@dataclass(frozen=True)
class Segment:
    path: str
    opened: datetime.datetime
    # Index within the gateway run; None for a legacy hourly file
    index: Optional[int]
    dup: int = 0

    @property
    def frames_path(self):
        return self.path[: -len(".json")] + FRAMES_SUFFIX

    @property
    def sort_key(self):
        return (self.opened, -1 if self.index is None else self.index, self.dup)


def root(config):
    """The recordings directory of a data_recorder connection config."""
    return config["filepath"].format(CONFIG=config.get("CONFIGPATH", ""))


def segment_path(root_dir, opened, index, dup=0):
    name = opened.strftime("%Y-%m-%d.%H-%M-%S") + f".{index:03d}"
    if dup:
        name += f"-{dup}"
    return os.path.join(
        root_dir,
        opened.strftime("%Y"),
        opened.strftime("%m"),
        opened.strftime("%d"),
        name + ".json",
    )


def parse(path):
    """The Segment a file name describes, or None if it is not one."""
    name = os.path.basename(path)
    m = SEGMENT_RE.match(name)
    try:
        if m:
            opened = datetime.datetime.strptime(
                f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H-%M-%S"
            )
            return Segment(path, opened, int(m.group(3)), int(m.group(4) or 0))
        m = LEGACY_RE.match(name)
        if m:
            opened = datetime.datetime.strptime(
                f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H"
            )
            return Segment(path, opened, None)
    except ValueError:
        # Matched the pattern but is not a real date, e.g. month 13
        pass
    return None


def list_segments(root_dir):
    """Every segment under root_dir, oldest first."""
    found = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames.sort()
        for name in filenames:
            seg = parse(os.path.join(dirpath, name))
            if seg is not None:
                found.append(seg)
    found.sort(key=lambda s: s.sort_key)
    return found


def _continues(prev, nxt):
    if prev.index is None or nxt.index is None:
        # Legacy hourly files follow on only from the hour before
        return (
            prev.index is None
            and nxt.index is None
            and nxt.opened == prev.opened + datetime.timedelta(hours=1)
        )
    # Index 000 is a gateway start, so a run ends where the next one begins
    return nxt.index == prev.index + 1


def playback_files(root_dir, start_time):
    """The files to replay from start_time: the segment open at that time and
    the rest of its gateway run, in order.  Empty if none covers it."""
    segs = list_segments(root_dir)
    i = None
    for n, seg in enumerate(segs):
        if seg.opened <= start_time:
            i = n
    if i is None:
        return []
    first = segs[i]
    if first.index is None and start_time >= first.opened + datetime.timedelta(
        hours=1
    ):
        return []
    files = [first.path]
    for prev, nxt in zip(segs[i:], segs[i + 1 :]):  # noqa: E203
        if not _continues(prev, nxt):
            break
        files.append(nxt.path)
    return files


def runs(root_dir):
    """Every gateway run under root_dir, oldest first, each a list of its
    segments in order.  A run starts at a segment the one before does not
    continue: index 000, or an hourly file with no file the hour before.
    The G3X export (BRF55) treats a run as one flight, as a G3X makes one
    log per power-up."""
    out = []
    for seg in list_segments(root_dir):
        if out and _continues(out[-1][-1], seg):
            out[-1].append(seg)
        else:
            out.append([seg])
    return out


def size_of(seg):
    """Bytes a segment holds on disk, its frame file included."""
    total = 0
    for p in (seg.path, seg.frames_path):
        try:
            total += os.path.getsize(p)
        except OSError:
            pass
    return total
