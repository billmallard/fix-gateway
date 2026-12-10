"""A recorder killed mid-write leaves every segment readable by data_playback.

The recorder runs in a child process, as it does in the gateway, flushing on
every interval into segments small enough to rotate every few intervals, with
another thread changing every key as fast as it can.  The child is killed with
SIGKILL, which no Python handler sees, and each segment is then replayed.
"""

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from unittest.mock import MagicMock, patch

from fixgw.plugins import data_playback
from fixgw.plugins.data_recorder import segments

CHILD = textwrap.dedent(
    """
    import logging, sys, threading
    from types import SimpleNamespace
    from fixgw.plugins import data_recorder

    keys = [f"KEY{n:03d}" for n in range(60)]
    data_recorder.database.listkeys = lambda: keys
    parent = SimpleNamespace(
        config={"CONFIGPATH": sys.argv[1], "filepath": "{CONFIG}/fdr", "frequency": 20,
                "key_prefixes": "all", "flush_seconds": 0, "segment_bytes": 20000,
                "max_bytes": 10**8, "min_free": 0},
        log=logging.getLogger("rec"),
        db_callback_add=lambda key, fn: None,
        db_read=lambda key: (0.0, False, False, False, False, False),
    )
    rec = data_recorder.MainThread(parent)
    rec.open_store()

    def churn():
        n = 0
        while True:
            n += 1
            for key in keys:
                rec.persist(key, (n * 1.5, False, False, False, False, False))

    threading.Thread(target=churn, daemon=True).start()
    rec.run()
    """
)


def _complete_lines(path):
    with open(path, "rb") as f:
        raw = f.read()
    lines = raw.split(b"\n")
    torn = lines.pop()  # after the last newline: empty, or a torn write
    return [json.loads(line) for line in lines], torn


def test_kill_mid_write_leaves_every_segment_readable(tmp_path):
    env = dict(os.environ)
    src = os.path.join(os.path.dirname(__file__), "..", "..", "..", "src")
    env["PYTHONPATH"] = os.pathsep.join([os.path.abspath(src), env.get("PYTHONPATH", "")])
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(tmp_path)], env=env)
    root = str(tmp_path / "fdr")
    try:
        deadline = time.monotonic() + 60
        while len(segments.list_segments(root)) < 4:
            assert child.poll() is None, "recorder exited on its own"
            assert time.monotonic() < deadline, "recorder did not rotate"
            time.sleep(0.05)
    finally:
        child.send_signal(signal.SIGKILL)
        child.wait()

    segs = segments.list_segments(root)
    for n, seg in enumerate(segs):
        lines, torn = _complete_lines(seg.path)
        if n < len(segs) - 1:
            # Closed before the kill: whole, with nothing torn
            assert torn == b""
            assert "frequency" in lines[0]
            assert len(lines[1]) == 60
        # Every segment, the open one included, replays to the end
        replayed = _play(seg.path)
        if lines[1:]:
            last = {}
            for line in lines[1:]:
                last.update(line)
            assert replayed == {k: tuple(v[:2] + v[3:]) for k, v in last.items()}


def test_a_torn_last_line_is_skipped(tmp_path):
    path = tmp_path / "seg.json"
    path.write_text(
        '{"frequency":"500","starttime":"2026-12-10T14:00:00"}\n'
        '{"ENG1":[1.0,0,0,0,0,0]}\n'
        '{"ENG1":[2.0,0,0,0'
    )
    assert _play(str(path)) == {"ENG1": (1.0, 0, 0, 0, 0)}


class _OnePass:
    """The playback files list: one pass over path, then stop the thread."""

    def __init__(self, path):
        self.path = path
        self.thread = None

    def __iter__(self):
        yield self.path
        self.thread.getout = True


def _play(path):
    """Replay one file through data_playback; the value each key ends on."""
    files = _OnePass(path)
    parent = MagicMock()
    parent.config = {"CONFIGPATH": "", "files": files}
    thread = data_playback.MainThread(parent)
    files.thread = thread
    items = {}

    def item(key):
        return items.setdefault(key, MagicMock(tol=0))

    with patch.object(data_playback.database, "get_raw_item", side_effect=item), patch.object(
        data_playback.time, "sleep"
    ):
        thread.run()
    return {key: m.value for key, m in items.items()}
