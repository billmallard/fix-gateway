"""Raw CAN-FIX frame capture, from the canfix receive thread to the recorder.

The canfix plugin offers every frame it receives to :data:`sink` when the
recorder has installed one.  ``offer`` only appends to a bounded deque, so it
never blocks and never touches the disk: a slow card cannot stall the bus
thread.  When the deque is full the oldest frame is dropped and counted.  The
recorder's own thread drains it and writes the frames beside the open segment.
"""

from collections import deque

# Installed by the data_recorder plugin when can_frames is on; None otherwise
sink = None


class FrameQueue:
    def __init__(self, maxlen):
        self.maxlen = maxlen
        self._q = deque(maxlen=maxlen)
        self.dropped = 0

    def offer(self, channel, msg):
        if len(self._q) >= self.maxlen:
            self.dropped += 1
        self._q.append(
            (
                msg.timestamp,
                channel,
                msg.arbitration_id,
                msg.is_extended_id,
                msg.is_remote_frame,
                bytes(msg.data),
            )
        )

    def drain(self):
        out = []
        try:
            while True:
                out.append(self._q.popleft())
        except IndexError:
            pass
        return out


def format_frame(frame):
    """One frame as a candump log line: ``(1702224000.123456) can0 183#FF0000E803``."""
    timestamp, channel, arbitration_id, extended, remote, data = frame
    can_id = f"{arbitration_id:08X}" if extended else f"{arbitration_id:03X}"
    payload = "R" if remote else data.hex().upper()
    return f"({timestamp:.6f}) {channel} {can_id}#{payload}\n"
