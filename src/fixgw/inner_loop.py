#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The inner-loop interface (FGC1, AER-8479): doc/flight_guidance.md
#  section 3, carried on the bus by Bill's ruling D1 (fix-gateway#619,
#  2026-12-18).

"""What crosses between the guidance computer and the inner loop it flies.

The guidance computer (the ``guidance`` plugin) owns the GA modes. The inner
loop owns attitude and the servos: today ArduPlane through the MAVLink
plugin's ``inner_loop: true`` role, in the tests a stand-in
(``tests/standin_inner_loop.py``). Everything between them is on the bus, in
``database/inner_loop.yaml``:

- ``ILCMD``, written by the guidance computer only: one ``"<seq> VERB args"``
  line per request (the AFC9 form). ``ENG`` and ``DISENG``; a lateral target,
  ``HDG <deg> <bank>`` or ``TRK <deg> <bank>``, degrees **true**, turning the
  short way at no more than the bank given; a vertical target, ``ALT <ft>``,
  ``VS <fpm> <ft>`` (a rate, never past the altitude given) or ``IAS <kt>``,
  feet **indicated** on the pilot's ``BARO``.
- ``ILPCMD`` and ``ILRCMD``, written by the guidance computer only, to an
  inner loop that flies attitude (``PATT`` and ``RATT`` in ``ILCAPS``;
  ATTKEYS1, Bill's ruling D10): the pitch and bank to fly, deg, a float per
  axis, every 10 Hz cycle, ``ILPCMD`` first. The inner loop takes the pair
  on the ``ILRCMD`` write (section 3.6.1).
- ``ILENG``, ``ILLAT``, ``ILVERT``, ``ILROLL``, ``ILPITCH``, ``ILCAPS`` and
  ``ILMSG``, written by the inner loop only: pitch and roll engaged, each at
  the level the guidance computer picked, on our commands or targets only;
  the targets it holds in ``ILCMD``'s form; the bank and pitch as flown,
  after its own limits; what it can fly; and why it is not flying ours.
- ``ILAROLL``, ``ILAPITCH`` and ``ILDATUM``, written by the inner loop only,
  for the guidance computer's monitors (FGCMON, sections 3.1 and 9.6): its
  own estimate of the bank and pitch, and how far its altitude datum offset
  has moved from where it last stepped (0 on the pilot's own datum). They
  are values, never verdicts: the bounds are the guidance computer's.
- ``ILPEFF``, written by the inner loop only, for the out-of-trim sensing
  (APTRIM1, section 9.9): the pitch effort it is holding, percent of its
  pitch servo's travel from the servo's trim position, nose up positive.
  ArduPlane's elevator output on the bench; on an aircraft, servo current or
  link strain. Never written by an inner loop that cannot sense it.

Nothing ArduPilot-specific is in this module, and a test fails if anything
here, in the stand-in or under ``plugins/guidance/`` names one
(``tools/check_guidance_imports.py``, section 3.5).

This module is the grammar both sides share, the echo check of section 7.1,
the filtered datum offset of section 3.1 for an inner loop that holds
altitude in a datum of its own, and ``InnerLoop``, the request plumbing every
implementation needs. Each implementation writes the state keys by name in
its own file, so the writer register's scan sees them.
"""
import collections
import math
import queue
import threading
import time

from fixgw import command_line
from fixgw.autopilot import claim, release
from fixgw.request_channel import RequestChannel

CMD_KEY = "ILCMD"
ATT_KEYS = ("ILPCMD", "ILRCMD")     # the attitude command, pitch then bank
STATE_KEYS = ("ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH", "ILCAPS",
              "ILMSG", "ILAROLL", "ILAPITCH", "ILDATUM", "ILPEFF")
INNER_LOOP_KEYS = "the inner-loop keys"

ENGAGE, DISENGAGE = "ENG", "DISENG"
LATERAL = ("HDG", "TRK")
VERTICAL = ("ALT", "VS", "IAS")
TARGETS = LATERAL + VERTICAL
# Section 3.6.3 (ATTKEYS1, D10): the attitude level, one word per axis. An
# inner loop that offers it takes ILPCMD (pitch) or ILRCMD (bank); the
# targets still go, and are still echoed, as its bounds. TATT and YATT are
# not words until ILTCMD and ILYCMD exist: no word without a key.
PITCH_ATT, ROLL_ATT = "PATT", "RATT"
CAPS = TARGETS + (PITCH_ATT, ROLL_ATT)      # ILCAPS's vocabulary, in this order
VERBS = (ENGAGE, DISENGAGE) + TARGETS       # ILCMD's
ATTITUDE, TARGET = "attitude", "target"     # the levels of an axis

BANK_MAX = 60.0         # deg: a bank limit is more than 0 and at most this;
                        # ILRCMD is within this either way
PITCH_MAX = 30.0        # deg: ILPCMD is within this either way
ATT_OLD_S = 0.3         # ILPCMD and ILRCMD's tol: older, the command is
                        # flown as the last one, with "Commands old"
ATT_LOSS_S = 1.0        # either key not written for this long: the inner
                        # loop lets go of both axes, "Commands stopped"
LAW_AGE_S = 0.2         # the guidance computer writes a command only from
                        # inputs sampled no longer ago than this (3.6.1)
ALT_RANGE = (-1000, 60000)      # ft, APALTREF's range
VS_MAX = 30000          # fpm, VSSEL's range
IAS_MAX = 999.9         # kt, IASSEL's range

ECHO_DEG = 1.0          # section 7.1: an echo within 1 deg and 20 ft
ECHO_FT = 20.0

COMMAND_LOSS_S = 2.0    # ILCMD is rewritten at 2 Hz while engaged; an inner
                        # loop that hears nothing for this long disengages
                        # itself, with "Commands stopped" (SITLAP1)
ACTED_MAX = 32          # how many lines acted on are remembered
MSG_HOLD_S = 10.0       # how long a message stays on ILMSG
MSG_MAX = 64


class Target(collections.namedtuple("Target", "verb values")):
    """One target: ``verb`` from ``TARGETS`` and its numbers, in ILCMD's
    units (heading true, deg; bank, deg; altitude indicated, ft; rate, fpm;
    airspeed, kt). ``str()`` is its ILCMD and ILLAT/ILVERT form."""

    __slots__ = ()

    @property
    def lateral(self):
        return self.verb in LATERAL

    def __str__(self):
        v = self.values
        if self.verb in LATERAL:
            return "%s %.1f %g" % (self.verb, v[0], v[1])
        if self.verb == "ALT":
            return "ALT %d" % v[0]
        if self.verb == "VS":
            return "VS %d %d" % v
        return "IAS %g" % v[0]


def _number(word, what):
    try:
        x = float(word)
    except (TypeError, ValueError):
        raise command_line.Refused(("args", what), "%s %r is not a number" % (what, word))
    if not math.isfinite(x):
        raise command_line.Refused(("args", what), "%s %r is not a number" % (what, word))
    return x


def _within(x, lo, hi, what):
    if not lo <= x <= hi:
        raise command_line.Refused(("args", what), "%s %g is outside %g to %g" % (what, x, lo, hi))
    return x


def target(verb, args):
    """The ``Target`` for a verb and its argument words. Raises
    ``command_line.Refused`` for a wrong count or a value out of range."""
    verb = verb.upper()
    counts = {"HDG": 2, "TRK": 2, "ALT": 1, "VS": 2, "IAS": 1}
    if verb not in counts:
        raise command_line.Refused(("verb", verb), "%s is not an inner-loop target" % verb)
    if len(args) != counts[verb]:
        raise command_line.Refused(("args", verb), "%s takes %d values, not %d"
                                   % (verb, counts[verb], len(args)))
    if verb in LATERAL:
        deg = _number(args[0], "heading") % 360.0
        bank = _number(args[1], "bank")
        if not 0.0 < bank <= BANK_MAX:
            # A zero bank limit is a turn ArduPlane flies at 0.3 deg (AFC8,
            # item 1): no turn at all. Refuse it rather than pass it on.
            raise command_line.Refused(("args", "bank"), "bank %g is not above 0 and at most %g"
                                       % (bank, BANK_MAX))
        return Target(verb, (round(deg, 1) % 360.0, bank))
    if verb == "ALT":
        return Target(verb, (int(round(_within(_number(args[0], "altitude"), *ALT_RANGE, "altitude"))),))
    if verb == "VS":
        rate = int(round(_within(_number(args[0], "rate"), -VS_MAX, VS_MAX, "rate")))
        limit = int(round(_within(_number(args[1], "altitude"), *ALT_RANGE, "altitude")))
        return Target(verb, (rate, limit))
    return Target(verb, (_within(_number(args[0], "airspeed"), 0.0, IAS_MAX, "airspeed"),))


def parse_target(text):
    """The ``Target`` an ILLAT or ILVERT holds, or None for ``""``. Raises
    ``command_line.Refused`` for text that is not a target."""
    words = ("" if text is None else str(text)).split()
    if not words:
        return None
    return target(words[0], words[1:])


def parse_request(line):
    """``(seq, verb, target)`` for one ILCMD line; ``target`` is None for
    ENG and DISENG. Raises ``command_line.Refused``."""
    seq, verb, args = command_line.parse(line)
    if verb in (ENGAGE, DISENGAGE):
        if args:
            raise command_line.Refused(("args", verb), "%s takes no values" % verb)
        return seq, verb, None
    if verb not in TARGETS:
        raise command_line.Refused(("verb", verb), "%s is not an inner-loop request" % verb)
    return seq, verb, target(verb, args)


def request_line(seq, what):
    """The ILCMD line for ``what``, ENG, DISENG or a ``Target``."""
    return "%d %s" % (seq, what)


def echoes(sent, held):
    """Section 7.1: does ``held`` (what ILLAT or ILVERT says the inner loop
    is flying) echo ``sent``, within 1 deg and 20 ft? The bank limit and a
    rate must match to the unit sent."""
    if sent is None or held is None:
        return sent is held
    if sent.verb != held.verb:
        return False
    if sent.verb in LATERAL:
        d = abs((sent.values[0] - held.values[0] + 180.0) % 360.0 - 180.0)
        return d <= ECHO_DEG and abs(sent.values[1] - held.values[1]) < 0.5
    if sent.verb == "ALT":
        return abs(sent.values[0] - held.values[0]) <= ECHO_FT
    if sent.verb == "VS":
        return (abs(sent.values[0] - held.values[0]) < 1
                and abs(sent.values[1] - held.values[1]) <= ECHO_FT)
    return abs(sent.values[0] - held.values[0]) < 1.0


class Levels(collections.namedtuple("Levels", "pitch roll")):
    """The level an inner loop offers on each axis, ``ATTITUDE``,
    ``TARGET`` or None (neither), from its ``ILCAPS`` (section 3.6.3).
    Attitude when its word is offered, else the whole autopilot's targets.
    The guidance computer picks them at engage and holds them while
    engaged: a change is an automatic disconnect, never a hand-over."""

    __slots__ = ()

    @property
    def attitude(self):
        """Either axis flies the attitude command."""
        return ATTITUDE in self

    def __str__(self):
        return "pitch %s, roll %s" % (self.pitch or "none", self.roll or "none")


def levels(offer):
    """The ``Levels`` an ``ILCAPS`` text offers."""
    words = set(str(offer or "").split(","))
    pitch = ATTITUDE if PITCH_ATT in words else (TARGET if words & set(VERTICAL) else None)
    roll = ATTITUDE if ROLL_ATT in words else (TARGET if words & set(LATERAL) else None)
    return Levels(pitch, roll)


# --------------------------------------------------------------------------
# The datum offset (section 3.1)
# --------------------------------------------------------------------------
DRIFT_FT_S = 0.5        # how fast the offset may follow a slow change
MISCOMPARE_FT = 100.0   # offset drift, or a reading this far off, is a miscompare
BARO_SETTLE_S = 2.0     # after a BARO change the offset steps to each reading
                        # for this long: ALT's writer may apply it a cycle late
ACQUIRE_S = 2.0         # the first offset: readings over at least this long,
ACQUIRE_FT = 20.0       # that agree within this (SITLAP1: a link's backlog,
                        # read in one burst, gave a first offset hundreds of
                        # feet off; the VS ramp stopped about 320 ft short)


class DatumOffset:
    """The pilot's indicated altitude minus the inner loop's own, for an
    inner loop that holds altitude in a datum of its own (ArduPlane's is not
    corrected for the altimeter setting; TALTSRC2, fix-gateway#538).

    **A filtered bias, not a per-send difference** (Safety and Compliance
    review, F10). Recomputed at every send, a frozen ``ALT`` still flagged
    valid would zero the error, and the target would follow the airplane
    wherever it drifted. So the offset steps only on a ``BARO`` change, and
    otherwise follows a reading at no more than ``DRIFT_FT_S``. The first
    offset is taken only from readings that span ``ACQUIRE_S`` of the
    caller's clock and agree within ``ACQUIRE_FT``: a link's backlog, read
    in one burst when the link opens, is a stale altitude, and a first
    offset taken from it held the targets hundreds of feet off (SITLAP1's
    SITL rehearsal). Until then ``own`` is None. ``miscompare``
    is true when it has drifted more than ``MISCOMPARE_FT`` since its last
    step, or the last reading is that far from it: the altitude half of
    ``AP MISCOMPARE``, which FGCMON raises. With ``ALT`` old, bad, failed or
    never written, the caller does not feed it, and the offset holds.

    The two numbers are proposals, tuned in SITLAP1 and fixed by decision D5.
    """

    def __init__(self, drift_ft_s=DRIFT_FT_S, bound_ft=MISCOMPARE_FT,
                 settle_s=BARO_SETTLE_S, acquire_s=ACQUIRE_S, acquire_ft=ACQUIRE_FT):
        self.drift_ft_s = drift_ft_s
        self.bound_ft = bound_ft
        self.settle_s = settle_s
        self.acquire_s = acquire_s
        self.acquire_ft = acquire_ft
        self.acquiring = []     # (time, reading) toward the first offset
        self.acquire_baro = None
        self.offset = None      # ft, indicated minus the inner loop's own
        self.stepped = None     # the offset at its last step
        self.reading = None     # the last reading
        self.baro = None
        self.settle_until = None
        self.at = None

    def update(self, indicated_ft, own_ft, baro, now):
        """One pair of valid readings, and the ``BARO`` they were taken on."""
        reading = indicated_ft - own_ft
        self.reading = reading
        if self.offset is None:
            self.baro, self.at = baro, now
            return self._acquire(reading, now)
        if baro != self.baro:
            self.settle_until = now + self.settle_s
        self.baro = baro
        if self.settle_until is not None and now <= self.settle_until:
            self.offset = self.stepped = reading
        else:
            dt = max(0.0, now - self.at)
            step = self.drift_ft_s * dt
            self.offset += max(-step, min(step, reading - self.offset))
        self.at = now
        return self.offset

    def _acquire(self, reading, now):
        # Start again on a reading that disagrees, or a new BARO.
        if any(abs(r - reading) > self.acquire_ft for _t, r in self.acquiring) \
                or self.baro != self.acquire_baro:
            self.acquiring = []
        self.acquire_baro = self.baro
        self.acquiring.append((now, reading))
        if now - self.acquiring[0][0] < self.acquire_s:
            return None
        rs = sorted(r for _t, r in self.acquiring)
        self.offset = self.stepped = rs[len(rs) // 2]
        self.acquiring = []
        return self.offset

    @property
    def miscompare(self):
        if self.offset is None:
            return False
        return self.distance > self.bound_ft

    @property
    def distance(self):
        """How far the offset has drifted since its last step, or the last
        reading is from it, the larger, ft: ``ILDATUM``. The guidance
        computer holds the bound (FGCMON); the inner loop reports the value.
        None before the first offset."""
        if self.offset is None:
            return None
        return max(abs(self.offset - self.stepped), abs(self.reading - self.offset))

    def own(self, indicated_ft):
        """An indicated altitude in the inner loop's datum, ft; None before
        the first reading."""
        return None if self.offset is None else indicated_ft - self.offset

    def indicated(self, own_ft):
        """The inverse of ``own``."""
        return None if self.offset is None else own_ft + self.offset


# --------------------------------------------------------------------------
# An implementation's request plumbing
# --------------------------------------------------------------------------
class Request(collections.namedtuple("Request", "seq verb target")):
    """One ILCMD line, parsed: ``target`` is None for ENG and DISENG."""

    __slots__ = ()


class BadRequest(collections.namedtuple("BadRequest", "text")):
    """An ILCMD write that does not parse: logged and said on ILMSG, never
    acted on."""

    __slots__ = ()


class Attitude(collections.namedtuple("Attitude", "pitch bank why")):
    """The attitude command to fly this cycle (``InnerLoop._attitude``):
    ``pitch`` and ``bank``, deg, or None for none yet; ``why`` is "" for a
    fresh command, ``OLD`` for one flown as the last, and the reason to let
    go of both axes when ``pitch`` is None and ``why`` is set."""

    __slots__ = ()

    @property
    def release(self):
        return self.pitch is None and bool(self.why)


OLD = "Commands old"
STOPPED = "Commands stopped"
NO_COMMAND = "No attitude command"


class InnerLoop:
    """An inner-loop implementation. A subclass sets ``NAME``, the plugin
    name its log lines start with, and ``CAPS``, what it can fly in ``CAPS``
    order: targets, and ``PATT`` and ``RATT`` for the attitude level. It sets
    ``parent`` (db_read / db_get_item / db_callback_add / db_callback_del)
    and ``log``, then calls ``_open``.

    ``_open`` checks the keys, stays off while another writer has written
    one of the state keys within its tol (an inner loop in another process,
    over netfix, in either direction: ILOOP2), takes the process-wide claim
    on them (one inner loop writes them; a second stays off and says who
    holds them), and listens on ILCMD: each write is one ``Request`` on ``requests``. What is
    on ILCMD at start is never acted on, and a line already acted on (the
    same seq and text) is not acted on again.

    **The attitude command** (section 3.6.1), for a subclass that offers
    ``PATT`` or ``RATT``: it also listens on ILPCMD and ILRCMD, and takes the
    pair on the ILRCMD write, with the last good ILPCMD heard since ENG, so a
    half-written pair is never flown. ``_attitude`` is what to fly each
    cycle, from the keys' age on the subclass's clock (``_now``): the newest
    pair; past ``ATT_OLD_S`` on either key, the same pair, "Commands old";
    past ``ATT_LOSS_S`` on either key, let go of both axes, "Commands
    stopped". A write flagged bad or failed is not heard, so it counts as
    old, and a non-finite one is refused by the database (NANKEY1). ENG and
    DISENG drop the pair: a command from before an engage is never flown.
    The age is computed here once, for every gateway-hosted provider."""

    NAME = None
    CAPS = ()
    # What the guidance computer reads off the holder of the inner-loop keys
    # (ATTLAW1), each measured on the inner loop's own airplane:
    # ``CAPTURE_LAG_S``, its lag behind a moving altitude target, s (None:
    # the guidance computer's default, unless its config states one), and
    # ``BANK_OVERSHOOT``, the fraction of a commanded bank it flies past it.
    CAPTURE_LAG_S = None
    BANK_OVERSHOOT = 0.0

    def _open(self):
        self.msg, self.msg_until = "", 0.0
        self.requests = queue.Queue()
        self.enabled = self._keys_present() and self._unheld() and self._claim()
        if not self.enabled:
            return
        self.acted = collections.deque(maxlen=ACTED_MAX)
        self.acted_lock = threading.Lock()
        # ILCMD by name, not CMD_KEY: the writer register's scan credits a
        # subclass with its base class's reads only by the literal key.
        line = self._read("ILCMD")
        try:
            self.acted.append((command_line.parse(line)[0], str(line).split()[1:]))
        except command_line.Refused:
            pass
        # The attitude command's state, under names of its own: a subclass
        # may use att_* for its own attitude (the MAVLink role's att_heard
        # is a clock time).
        self._cmd_lock = threading.Lock()
        self._cmd_pitch = None          # the last good ILPCMD since ENG
        self._cmd_pair = None           # (pitch, bank), taken on ILRCMD
        self._cmd_heard = {}            # key -> when last written good
        self._cmd_why = ""              # _attitude's last why, for the log
        self._cmd_listening = False
        self.channel = RequestChannel(self.parent)
        self.channel.listen("ILCMD", self._on_request)
        if levels(",".join(self.CAPS)).attitude:
            self._listen_attitude()

    def _listen_attitude(self):
        """Listen on the attitude command, once."""
        if self._cmd_listening:
            return
        self._cmd_listening = True
        # By name, as ILCMD: the writer register credits the read so.
        self.channel.listen("ILPCMD", self._on_pitch_command)
        self.channel.listen("ILRCMD", self._on_bank_command)

    def _now(self):
        """The clock the keys' age is measured on, s. A subclass with a
        clock of its own (a test's, a model's) returns it."""
        return time.monotonic()

    def _keys_present(self):
        missing = []
        keys = (CMD_KEY,) + STATE_KEYS
        if levels(",".join(self.CAPS)).attitude:
            keys += ATT_KEYS
        for key in keys:
            try:
                self.parent.db_get_item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.error("%s: inner loop off: the database has no %s "
                           "(add database/inner_loop.yaml)", self.NAME,
                           ", ".join(missing))
            return False
        return True

    def _unheld(self):
        """No other writer has written an ``IL*`` state key within its tol
        (ILOOP2; doc/own_inner_loop.md section 1, S&C 1 and Arch 1). The
        claim below is a dict in this process, which cannot see an inner
        loop that writes over netfix; this sees one in either direction.
        ``ILCMD`` is not counted: the inner loop reads it. Each state key has
        a tol, and every inner loop rewrites it within that tol, so a fresh
        value from another writer is another inner loop, live."""
        found = self._foreign_writer()
        if found is not None:
            self.log.error("%s: inner loop off: %s wrote %s within its tol: "
                           "another inner loop is live", self.NAME, *found)
            return False
        return True

    def _foreign_writer(self):
        """(writer, key) for the first state key another writer wrote
        within its tol, or None. The writers and the time are the
        database's (a netfix parent's mirror keeps both for what it hears
        from the bus)."""
        now = time.time()
        # This implementation's own names: its config name, and the plugin
        # the database credits its writes to (fixgw.plugins.<plugin>...).
        module = type(self).__module__.split(".")
        own = {self.NAME, module[2] if module[:2] == ["fixgw", "plugins"] and len(module) > 2 else None}
        for key in STATE_KEYS:
            item = self.parent.db_get_item(key)
            others = [w for w in getattr(item, "writers", ()) or ()
                      if str(w).split(":")[0] not in own]
            tol = (getattr(item, "tol", 0) or 0) / 1000.0
            if others and tol > 0 and now - item.timestamp <= tol:
                return others[-1], key
        return None

    def _claim(self):
        holder = claim(INNER_LOOP_KEYS, self.NAME, self)
        if holder is not None:
            self.log.error("%s: inner loop off: %s already writes %s",
                           self.NAME, holder, INNER_LOOP_KEYS)
            return False
        return True

    def _read(self, key):
        v = self.parent.db_read(key)
        return v[0] if isinstance(v, tuple) else v

    def _say(self, text, now):
        self.msg, self.msg_until = text[:MSG_MAX], now + MSG_HOLD_S
        self.log.info("%s: inner loop: %s", self.NAME, text)

    def _said(self, now):
        """The message still on hold, or ""."""
        if self.msg and now >= self.msg_until:
            self.msg = ""
        return self.msg

    def _on_request(self, line):
        """One ILCMD write, on the writer's thread."""
        try:
            seq, verb, tgt = parse_request(line)
        except command_line.Refused as exc:
            self.log.warning("%s: inner loop: ILCMD %s", self.NAME, exc.text)
            self.requests.put(BadRequest(('ILCMD "%s": %s' % (
                "" if line is None else str(line).strip(), exc.text))[:MSG_MAX]))
            return
        key = (seq, str(line).split()[1:])
        with self.acted_lock:
            if key in self.acted:
                return
            self.acted.append(key)
        if verb in (ENGAGE, DISENGAGE):
            # In write order, on the writer's thread: a pair written after
            # this ENG, in the same cycle, is kept.
            with self._cmd_lock:
                self._cmd_pitch = self._cmd_pair = None
                self._cmd_heard = {}
        self.requests.put(Request(seq, verb, tgt))

    def _good(self, key):
        _v, _ann, _old, bad, fail, _sec = self.parent.db_get_item(key).value
        return not (bad or fail)

    def _on_pitch_command(self, value):
        """One ILPCMD write, on the writer's thread: held for the pair."""
        if not self._good("ILPCMD"):
            return
        with self._cmd_lock:
            self._cmd_pitch = max(-PITCH_MAX, min(PITCH_MAX, float(value)))
            self._cmd_heard["ILPCMD"] = self._now()

    def _on_bank_command(self, value):
        """One ILRCMD write: the pair is taken now, with the pitch held."""
        if not self._good("ILRCMD"):
            return
        with self._cmd_lock:
            self._cmd_heard["ILRCMD"] = self._now()
            if self._cmd_pitch is not None:
                self._cmd_pair = (self._cmd_pitch, max(-BANK_MAX, min(BANK_MAX, float(value))))

    def _attitude(self, since, now):
        """The ``Attitude`` to fly at ``now``, engaged at attitude level
        since ``since``, on ``_now``'s clock. Before the first pair, none:
        the subclass holds the attitude it had, for ``ATT_LOSS_S`` at most."""
        with self._cmd_lock:
            pair, heard = self._cmd_pair, dict(self._cmd_heard)
        if pair is None:
            a = Attitude(None, None, NO_COMMAND if now - since > ATT_LOSS_S else "")
        else:
            age = max(now - heard.get(k, since) for k in ATT_KEYS)
            if age > ATT_LOSS_S:
                a = Attitude(None, None, STOPPED)
            else:
                a = Attitude(pair[0], pair[1], OLD if age > ATT_OLD_S else "")
        if a.why != self._cmd_why:
            self._cmd_why = a.why
            if a.why == OLD:
                self.log.warning("%s: inner loop: %s: flying the last", self.NAME, OLD)
            elif not a.why and pair is not None:
                self.log.info("%s: inner loop: commands again", self.NAME)
        return a

    def pending(self):
        return self.enabled and not self.requests.empty()

    def _take(self):
        """The queued requests, oldest first."""
        while True:
            try:
                yield self.requests.get_nowait()
            except queue.Empty:
                return

    def close(self):
        if self.enabled:
            self.channel.close()
            release(INNER_LOOP_KEYS, self)
