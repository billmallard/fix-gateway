import threading
import time
import fixgw.plugin as plugin
import fixgw.database as database
from collections import OrderedDict
import json
import datetime
import os

from . import frames
from . import segments

# A config that leaves these out still gets a disk cap: the recorder never
# writes without one.
DEFAULTS = {
    "max_bytes": 1024**3,
    "min_free": "15%",
    "segment_bytes": 64 * 1024**2,
    "flush_seconds": 10,
    "can_frames": False,
    "can_frame_queue": 20000,
}


def _floor_bytes(min_free, total_bytes):
    """min_free as bytes: an integer, or a string such as "15%" of the disk."""
    if isinstance(min_free, str) and min_free.strip().endswith("%"):
        return int(total_bytes * float(min_free.strip()[:-1]) / 100)
    return int(min_free)


class SegmentStore:
    """The open segment and the disk budget of every segment under root.

    Each flush first makes room: while the recordings would pass max_bytes,
    or the disk's free space would fall below min_free, the oldest closed
    segment is deleted, its frame file with it.  The open segment is never
    deleted.  If deleting every closed segment is not enough, the flush is
    dropped and counted, and recording resumes once there is room.
    """

    def __init__(self, root, max_bytes, min_free, segment_bytes, log):
        self.root = root
        self.max_bytes = max_bytes
        self.min_free = min_free
        self.segment_bytes = segment_bytes
        self.log = log
        self.open = None
        self.open_bytes = 0
        self.index = -1
        self.pruned = 0
        self.dropped = 0
        self.paused = False
        os.makedirs(root, exist_ok=True)
        self.used = sum(segments.size_of(s) for s in segments.list_segments(root))

    def free_bytes(self):
        st = os.statvfs(self.root)
        return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize

    def start_segment(self, now):
        """Close the open segment and open the next one, named for now."""
        self.close()
        index = self.index + 1
        dup = 0
        while True:
            path = segments.segment_path(self.root, now, index, dup)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                with open(path, "x"):
                    pass
                break
            except FileExistsError:
                dup += 1
        # The new name has to survive a power cut along with what is in it
        dfd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
        self.index = index
        self.open = segments.parse(path)
        self.open_bytes = 0
        return self.open

    def close(self):
        self.open = None
        self.open_bytes = 0

    def _over(self, need):
        if self.used + need > self.max_bytes:
            return True
        free, total = self.free_bytes()
        return free - need < _floor_bytes(self.min_free, total)

    def _prune_oldest(self):
        for seg in segments.list_segments(self.root):
            if self.open is not None and seg.path == self.open.path:
                continue
            size = segments.size_of(seg)
            for p in (seg.path, seg.frames_path):
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
            self.used = max(0, self.used - size)
            self.pruned += 1
            self.log.info(f"Pruned recording {seg.path} ({size} bytes)")
            self._remove_empty_dirs(os.path.dirname(seg.path))
            return True
        return False

    def _remove_empty_dirs(self, path):
        root = os.path.abspath(self.root)
        path = os.path.abspath(path)
        while path != root and path.startswith(root):
            try:
                os.rmdir(path)
            except OSError:
                return
            path = os.path.dirname(path)

    def write(self, lines, frame_lines=()):
        """Append lines to the open segment and frame_lines beside it, then
        fsync.  Returns False if they were dropped instead."""
        data = "".join(lines).encode()
        fdata = "".join(frame_lines).encode()
        need = len(data) + len(fdata)
        if need == 0:
            return True
        if self.open is None:
            self.dropped += 1
            return False
        while self._over(need):
            if not self._prune_oldest():
                if not self.paused:
                    self.log.warning(
                        f"Recording paused: {need} bytes would pass the disk cap "
                        f"({self.max_bytes} bytes, free floor {self.min_free})"
                    )
                self.paused = True
                self.dropped += 1
                return False
        if self.paused:
            self.log.warning("Recording resumed")
            self.paused = False
        for path, chunk in ((self.open.path, data), (self.open.frames_path, fdata)):
            if chunk:
                with open(path, "ab") as f:
                    f.write(chunk)
                    f.flush()
                    os.fsync(f.fileno())
        self.used += need
        self.open_bytes += need
        return True


class MainThread(threading.Thread):
    def __init__(self, parent):
        super(MainThread, self).__init__()
        self.getout = False  # indicator for when to stop
        self.parent = parent  # parent plugin object
        self.log = parent.log  # simplifies logging
        self.config = dict(DEFAULTS)
        self.config.update(parent.config)

        self.data = dict()
        self.data_lock = threading.Lock()
        self.starttime = time.monotonic()
        self.frames = None
        if self.config["can_frames"]:
            self.frames = frames.FrameQueue(int(self.config["can_frame_queue"]))
        self.store = None
        self.lines = []
        self.frame_lines = []
        self.resnapshot = False
        self.get_all_data(callbacks=True)

    def open_store(self):
        max_bytes = int(self.config["max_bytes"])
        if max_bytes <= 0:
            raise ValueError("data_recorder max_bytes must be a positive byte count")
        flush = float(self.config["flush_seconds"])
        if not 0 <= flush <= 300:
            raise ValueError("data_recorder flush_seconds must be from 0 to 300")
        # A segment can only be pruned once closed, so keep several under the cap
        segment_bytes = min(int(self.config["segment_bytes"]), max_bytes // 4)
        self.store = SegmentStore(
            segments.root(self.config),
            max_bytes,
            self.config["min_free"],
            segment_bytes,
            self.log,
        )

    # callback
    def persist(self, key, value, udata=None):
        # Setting aux data can land us here
        # Playback does not support playing back aux data
        # So for now we ignore aux data changes
        if isinstance(value, tuple):
            data = [
                value[0],
                int(value[1]),
                int(value[2]),
                int(value[3]),
                int(value[4]),
                int(value[5]),
            ]
            with self.data_lock:
                self.data[key] = data

    def get_all_data(self, callbacks=False):
        # Create callbacks for defined keys
        for key in database.listkeys():
            if self.config["key_prefixes"] == "all":
                if callbacks:
                    self.parent.db_callback_add(key, self.persist)
                else:
                    # Get and save data as of now
                    key_data = self.parent.db_read(key)
                    data = [
                        key_data[0],
                        int(key_data[1]),
                        int(key_data[2]),
                        int(key_data[3]),
                        int(key_data[4]),
                        int(key_data[5]),
                    ]
                    with self.data_lock:
                        self.data[key] = data
            elif isinstance(self.config["key_prefixes"], list):
                for sw in self.config["key_prefixes"]:
                    if key.startswith(sw):
                        if callbacks:
                            self.parent.db_callback_add(key, self.persist)
                        else:
                            # Get and save data as of now
                            key_data = self.parent.db_read(key)
                            data = [
                                key_data[0],
                                int(key_data[1]),
                                int(key_data[2]),
                                int(key_data[3]),
                                int(key_data[4]),
                                int(key_data[5]),
                            ]
                            with self.data_lock:
                                self.data[key] = data
                        break
        if callbacks:
            self.starttime = time.monotonic()

    def flush(self):
        lines, self.lines = self.lines, []
        frame_lines, self.frame_lines = self.frame_lines, []
        try:
            written = self.store.write(lines, frame_lines)
        except Exception:
            written = False
            self.store.dropped += 1
            self.log_throttled("write", "Unable to write data to the recording")
        if not written and lines:
            # Intervals were lost, so the next one carries every key again
            self.resnapshot = True

    def log_throttled(self, kind, message):
        # Only log a message every 5 minutes, no sense spamming the logs
        now = time.monotonic()
        last = self._log_times.get(kind)
        if last is None or now - last > 300:
            self._log_times[kind] = now
            self.log.exception(message)

    def run(self):
        self._log_times = {}
        if self.store is None:
            self.open_store()
        hour = None
        flush_seconds = float(self.config["flush_seconds"])
        next_flush = time.monotonic() + flush_seconds
        while not self.getout:
            now = datetime.datetime.now()
            # A new segment at gateway start, at each hour, and past the size
            # limit; each begins with a header and a snapshot of every key
            if (
                hour != now.hour
                or self.store.open is None
                or self.store.open_bytes >= self.store.segment_bytes
            ):
                self.flush()
                try:
                    self.store.start_segment(now)
                    hour = now.hour
                    self.resnapshot = True
                except Exception:
                    self.store.close()
                    self.log_throttled(
                        "open", f"Unable to open a recording under {self.store.root}"
                    )
            if self.resnapshot:
                self.resnapshot = False
                if self.store.open is not None and self.store.open_bytes == 0:
                    # Nothing of this segment is on disk yet, its header
                    # included, so it goes out with the snapshot
                    self.lines.append(
                        json.dumps(
                            {
                                "frequency": f"{self.config['frequency']}",
                                "starttime": f"{now.isoformat()}",
                            },
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                self.get_all_data(callbacks=False)
            # Swap buffers so new incoming callbacks belong to the next interval.
            with self.data_lock:
                data = self.data
                self.data = dict()
            self.lines.append(f"{json.dumps(data, separators=(',', ':'))}\n")
            if self.frames is not None:
                self.frame_lines.extend(
                    frames.format_frame(f) for f in self.frames.drain()
                )
            if time.monotonic() >= next_flush:
                self.flush()
                next_flush = time.monotonic() + flush_seconds
            # Wait for remainder of frequency interval
            time.sleep(
                (self.config["frequency"] / 1000)
                - (
                    (time.monotonic() - self.starttime)
                    % (self.config["frequency"] / 1000)
                )
            )
        if self.frames is not None:
            self.frame_lines.extend(frames.format_frame(f) for f in self.frames.drain())
        self.flush()
        self.store.close()

    def stop(self):
        self.getout = True


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        self.thread = MainThread(self)
        self.status = OrderedDict()

    def run(self):
        self.thread.open_store()
        frames.sink = self.thread.frames
        self.thread.start()

    def stop(self):
        if frames.sink is self.thread.frames:
            frames.sink = None
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(1.0)
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        store = self.thread.store
        if store is None:
            return self.status
        self.status["Segment"] = store.open.path if store.open else "none"
        self.status["Recorded Bytes"] = store.used
        self.status["Cap Bytes"] = store.max_bytes
        self.status["Paused For Cap"] = store.paused
        self.status["Pruned Segments"] = store.pruned
        self.status["Dropped Writes"] = store.dropped
        if self.thread.frames is not None:
            self.status["Dropped Frames"] = self.thread.frames.dropped
        return self.status
