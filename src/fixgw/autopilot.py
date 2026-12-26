#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The autopilot key contract an autopilot source adapter speaks, declared
#  once (PROV4, AER-7018).

"""What every autopilot source shares (doc/autopilot_keys.md).

The keys are generic: any autopilot writes the same state keys and answers
the same request keys. What differs is the transport, which of the state keys
the autopilot can report, and how it acts on a request. So this module owns
the key lists and the plumbing every source needs, and an adapter
(``plugins/xplane/autopilot.py``, ``plugins/guidance/computer.py``) subclasses
``Adapter``, declares the state keys it provides, and keeps its own transport,
state mapping and request handling.

``Adapter`` gives a source:

- the check that the database has every key it needs, or it stays off;
- the request channel (AFC9, AER-8335): ``APCMD`` is one line,
  ``"<seq> VERB"``, so a request and its seq land in one write and two heads
  cannot cross them.  Each write is one request (``RequestChannel``: what is
  on the key at start is never replayed, and a flag change is no request),
  and the verb is queued on ``requests``.  A line already acted on (the same
  seq and verb, or the line on the key at start) is not acted on again; a
  line that does not parse is queued as a ``BadLine``, which the adapter
  refuses on ``APMSG``;
- ``_say``, which puts a message for the pilot on ``APMSG`` and in the log,
  and ``say``, which lets another plugin in the process do the same through
  whichever source holds the keys;
- the disconnect alert (APDISC1, AER-8181): ``APDISC`` latched with its cause
  on ``APDISCSRC``. A disengage that follows the pilot's own disconnect (the
  disconnect switch, or a disconnect the adapter sent for a request) is
  ``PILOT`` and clears itself after ``pilot_disc_s``; any other is ``AUTO``
  and holds until acknowledged. An unknown cause is ``AUTO``. ``APDISC``
  commits the pair: an adapter writes
  ``APDISCSRC`` before ``APDISC`` when the alert is set and after it when the
  alert clears, so through netfix's in-order updates a reader never sees
  ``APDISC`` set with an empty cause, which reads as ``AUTO``. Each adapter
  writes the two keys by name, so the writer register's scan sees them;
- the one-source claim (FGC1, AER-8479; doc/flight_guidance.md section 8):
  the first source to open takes the autopilot state keys for the process,
  and any other stays off with a log line naming the holder. A second source
  is a start-up error, not two writers fighting on the FMA. ``claim`` is
  shared with the inner-loop keys (``fixgw.inner_loop``), which have the same
  one-writer rule.
"""
import collections
import queue
import threading

from fixgw import command_line
from fixgw.autopilot_names import DISC_SOURCES
from fixgw.request_channel import RequestChannel

PILOT, AUTO = DISC_SOURCES

# The key groups one source holds per process, and what the log calls them.
AUTOPILOT_KEYS = "the autopilot keys"

# The keys an autopilot source writes, in database/autopilot.yaml's order.
STATE_KEYS = ("APENG", "FDENG", "YDENG", "APLAT", "APLATARM", "APVERT",
              "APVERTARM", "APALTCAP", "APALTREF", "FDPITCH", "FDROLL",
              "APCAPS", "APMSG", "APDISC", "APDISCSRC")
# The pilot's request: APCMD, "<seq> VERB", acted on once per write.
READ_KEYS = ("APCMD",)
ACTED_MAX = 32      # how many lines acted on are remembered, to drop a re-send

MSG_HOLD_S = 10.0   # how long a message stays on APMSG
MSG_MAX = 64

PILOT_DISC_S = 5.0  # a pilot disconnect's alert clears itself after this
DISC_PAIR_S = 2.0   # a disengage this soon after the pilot's disconnect is
                    # the pilot's: X-Plane answers in a reply or two, and
                    # ArduPlane reports its mode in a 1 Hz heartbeat


_claims = {}            # group -> (name, holder)
_claims_lock = threading.Lock()


def claim(group, name, holder):
    """Take ``group`` for ``holder``, a source named ``name``. Returns None
    when it is taken, or the name of the source that already holds it. The
    first to ask keeps it until it releases it."""
    with _claims_lock:
        held = _claims.get(group)
        if held is not None and held[1] is not holder:
            return held[0]
        _claims[group] = (name, holder)
        return None


def release(group, holder):
    """Give ``group`` up, if ``holder`` has it."""
    with _claims_lock:
        held = _claims.get(group)
        if held is not None and held[1] is holder:
            del _claims[group]


def holder_of(group):
    """The source holding ``group``, or None."""
    with _claims_lock:
        held = _claims.get(group)
        return None if held is None else held[1]


def release_all():
    """Forget every claim: for tests, which open many sources in one
    process."""
    with _claims_lock:
        _claims.clear()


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
        self.enabled = self._keys_present() and self._claim()
        if not self.enabled:
            return
        self.acted = collections.deque(maxlen=ACTED_MAX)
        self.acted_lock = threading.Lock()   # netfix clients write on their own threads
        try:
            # The line on the bus at start is acted on already: a client that
            # reconnects and re-sends it is not asking again.
            self.acted.append(command_line.parse(self._read("APCMD"))[:2])
        except command_line.Refused:
            pass
        self.channel = RequestChannel(self.parent)
        self.channel.listen("APCMD", self._on_request)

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

    def _claim(self):
        holder = claim(AUTOPILOT_KEYS, self.NAME, self)
        if holder is not None:
            self.log.error("%s: autopilot source off: %s already writes %s",
                           self.NAME, holder, AUTOPILOT_KEYS)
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

    def _on_request(self, line):
        """One APCMD write, on the writer's thread: queue its verb.  Two
        heads that took the same seq from the bus still make two requests
        when their verbs differ; the same line twice is one request."""
        try:
            seq, verb, _args = command_line.parse(line)
        except command_line.Refused as exc:
            self.log.warning("%s: autopilot: APCMD %s", self.NAME, exc.text)
            self.requests.put(BadLine(line))
            return
        with self.acted_lock:
            if (seq, verb) in self.acted:
                self.log.info("%s: autopilot: APCMD %r already acted on",
                              self.NAME, line)
                return
            self.acted.append((seq, verb))
            self.requests.put(verb)

    def close(self):
        if self.enabled:
            self.channel.close()
            release(AUTOPILOT_KEYS, self)


class Notice:
    """A message for the pilot, queued with the requests: the source says
    ``text`` on APMSG and acts on nothing."""

    def __init__(self, text):
        self.text = str(text)[:MSG_MAX]


class BadLine(Notice):
    """An APCMD write that is not ``"<seq> VERB"``: refused on APMSG, never
    acted on.  A bare verb is what a head from before AFC9 writes."""

    def __init__(self, line):
        super().__init__('APCMD "{}" is not "<seq> VERB"'.format(
            "" if line is None else str(line).strip()))


def say(text):
    """Put ``text`` on APMSG through the source that holds the autopilot
    keys, on that source's own loop, as it says a refusal (XPAPOFF1). A
    plugin that is not the source never writes APMSG itself: the key has one
    writer. Returns the source's name, or None when no source holds the
    keys and nothing is said."""
    with _claims_lock:
        held = _claims.get(AUTOPILOT_KEYS)
    if held is None:
        return None
    name, holder = held
    holder.requests.put(Notice(text))
    return name
