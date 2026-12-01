#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The autopilot key contract an autopilot source adapter speaks, declared
#  once (PROV4, AER-7018).

"""What every autopilot source shares (doc/autopilot_keys.md).

The keys are generic: any autopilot writes the same state keys and answers
the same request keys. What differs is the transport, which of the state keys
the autopilot can report, and how it acts on a request. So this module owns
the key lists and the plumbing every source needs, and an adapter
(``plugins/xplane/autopilot.py``, ``plugins/mavlink/autopilot.py``) subclasses
``Adapter``, declares the state keys it provides, and keeps its own transport,
state mapping and request handling.

``Adapter`` gives a source:

- the check that the database has every key it needs, or it stays off;
- the request baseline: ``APCMDSEQ`` is read at start, and only a later
  change is a request (never replay one), queued on ``requests``;
- ``_say``, which puts a message for the pilot on ``APMSG`` and in the log.
"""
import queue

# The keys an autopilot source writes, in database/autopilot.yaml's order.
STATE_KEYS = ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT",
              "APVERTARM", "APALTCAP", "APALTREF", "FDPITCH", "FDROLL",
              "APCAPS", "APMSG", "APDISC")
# The pilot's request: APCMD, acted on when APCMDSEQ changes.
READ_KEYS = ("APCMD", "APCMDSEQ")

MSG_HOLD_S = 10.0   # how long a message stays on APMSG
MSG_MAX = 64


class Adapter:
    """An autopilot source. A subclass sets ``NAME``, the plugin name its log
    lines start with, and ``PROVIDES``, the state keys it writes, in
    ``STATE_KEYS`` order. It sets ``parent`` (db_read / db_get_item /
    db_callback_add / db_callback_del) and ``log``, then calls ``_open``."""

    NAME = None
    PROVIDES = STATE_KEYS
    NEEDS = ()      # other keys the adapter cannot run without

    def _open(self):
        """Check the keys and take the request baseline. Sets ``enabled``."""
        self.msg, self.msg_until = "", 0.0
        self.requests = queue.Queue()
        self.enabled = self._keys_present()
        if not self.enabled:
            return
        self.seq = self._read("APCMDSEQ")
        self.parent.db_callback_add("APCMDSEQ", self._on_seq)

    def _keys_present(self):
        missing = []
        for key in self.PROVIDES + READ_KEYS + self.NEEDS:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error(
                "%s: autopilot adapter off: the database has no %s "
                "(add database/autopilot.yaml)%s", self.NAME,
                ", ".join(missing), self._off_note())
            return False
        return True

    def _off_note(self):
        """More for the pilot when the adapter stays off, after the keys."""
        return ""

    def _read(self, key):
        v = self.parent.db_read(key)
        return v[0] if isinstance(v, tuple) else v

    def _say(self, text, now):
        self.msg, self.msg_until = text[:MSG_MAX], now + MSG_HOLD_S
        self.log.info("%s: autopilot: %s", self.NAME, text)

    def _on_seq(self, key, value, udata):
        """APCMDSEQ callback, on the writer's thread: queue the request."""
        seq = value[0] if isinstance(value, tuple) else value
        if seq == self.seq:
            return
        self.seq = seq
        self.requests.put(str(self._read("APCMD")).strip().upper())

    def close(self):
        if self.enabled:
            try:
                self.parent.db_callback_del("APCMDSEQ", self._on_seq)
            except Exception:
                pass
