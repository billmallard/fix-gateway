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
- ``_say``, which puts a message for the pilot on ``APMSG`` and in the log;
- the disconnect alert (APDISC1, AER-8181): ``APDISC`` latched with its cause
  on ``APDISCSRC``. A disengage that follows the pilot's own disconnect (the
  disconnect switch, or a disconnect the adapter sent for a request) is
  ``PILOT`` and clears itself after ``pilot_disc_s``; any other is ``AUTO``
  and holds until acknowledged. An unknown cause is ``AUTO``. ``APDISC``
  commits the pair, as ``APCMDSEQ`` does for ``APCMD``: an adapter writes
  ``APDISCSRC`` before ``APDISC`` when the alert is set and after it when the
  alert clears, so through netfix's in-order updates a reader never sees
  ``APDISC`` set with an empty cause, which reads as ``AUTO``. Each adapter
  writes the two keys by name, so the writer register's scan sees them.
"""
import queue

from fixgw.autopilot_names import DISC_SOURCES

PILOT, AUTO = DISC_SOURCES

# The keys an autopilot source writes, in database/autopilot.yaml's order.
STATE_KEYS = ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT",
              "APVERTARM", "APALTCAP", "APALTREF", "FDPITCH", "FDROLL",
              "APCAPS", "APMSG", "APDISC", "APDISCSRC")
# The pilot's request: APCMD, acted on when APCMDSEQ changes.
READ_KEYS = ("APCMD", "APCMDSEQ")

MSG_HOLD_S = 10.0   # how long a message stays on APMSG
MSG_MAX = 64

PILOT_DISC_S = 5.0  # a pilot disconnect's alert clears itself after this
DISC_PAIR_S = 2.0   # a disengage this soon after the pilot's disconnect is
                    # the pilot's: X-Plane answers in a reply or two, and
                    # ArduPlane reports its mode in a 1 Hz heartbeat


class Adapter:
    """An autopilot source. A subclass sets ``NAME``, the plugin name its log
    lines start with, and ``PROVIDES``, the state keys it writes, in
    ``STATE_KEYS`` order. It sets ``parent`` (db_read / db_get_item /
    db_callback_add / db_callback_del) and ``log``, then calls ``_open``."""

    NAME = None
    PROVIDES = STATE_KEYS
    NEEDS = ()      # other keys the adapter cannot run without
    pilot_disc_s = PILOT_DISC_S

    def _open(self):
        """Check the keys and take the request baseline. Sets ``enabled``."""
        self.msg, self.msg_until = "", 0.0
        self.requests = queue.Queue()
        self.disc_latched, self.disc_src, self.disc_until = False, "", None
        self.pilot_disc_at = None   # clock time of the pilot's last disconnect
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

    # ------------------------------------------------------------------
    # The disconnect alert: APDISC, and its cause on APDISCSRC
    # ------------------------------------------------------------------
    def _pilot_disconnect(self, now):
        """The pilot just disconnected: the switch, or a request the adapter
        sent as a disconnect. A disengage within DISC_PAIR_S is theirs."""
        self.pilot_disc_at = now

    def _disengaged(self, now):
        """Latch the alert for a disengage the source reported, with its
        cause. A pilot disconnect never replaces an AUTO alert not yet
        acknowledged: when unsure, the alert that waits."""
        pilot = (self.pilot_disc_at is not None
                 and now - self.pilot_disc_at <= DISC_PAIR_S)
        self.pilot_disc_at = None
        if pilot and self.disc_src != AUTO:
            self.disc_src, self.disc_until = PILOT, now + self.pilot_disc_s
        else:
            self.disc_src, self.disc_until = AUTO, None
        self.disc_latched = True
        return self.disc_src

    def _acknowledge(self, why):
        """Clear the alert. Returns False when none was latched."""
        if not self.disc_latched:
            return False
        self.log.info("%s: autopilot disconnect (%s) %s", self.NAME,
                      self.disc_src, why)
        self.disc_latched, self.disc_src, self.disc_until = False, "", None
        return True

    def _disc_expire(self, now):
        """A PILOT alert clears itself pilot_disc_s after the disengage."""
        if self.disc_until is not None and now >= self.disc_until:
            self._acknowledge("cleared itself")

    def _switch_press(self, engaged, now):
        """The pilot's disconnect switch, pressed. Engaged, it is the pilot's
        disconnect: returns True, and the caller disconnects where the
        source needs it to. Disengaged, it acknowledges a latched alert; with
        none latched it does nothing. It never acknowledges while engaged."""
        if engaged:
            self._pilot_disconnect(now)
            return True
        self._acknowledge("acknowledged by the disconnect switch")
        return False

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
