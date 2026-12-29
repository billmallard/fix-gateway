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
- ``ILMON``, written by the inner loop only (ILMON1, section 9.13): what it
  brings of its own monitoring, comma-separated words of ``MON``. The
  guidance computer holds it against the installation's monitoring tier at
  engage. None written is none brought.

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

from fixgw import command_line, plugin
from fixgw.autopilot import claim, release
from fixgw.request_channel import RequestChannel

CMD_KEY = "ILCMD"
ATT_KEYS = ("ILPCMD", "ILRCMD")     # the attitude command, pitch then bank
STATE_KEYS = ("ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH", "ILCAPS",
              "ILMSG", "ILAROLL", "ILAPITCH", "ILDATUM", "ILPEFF", "ILMON")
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
# Section 9.13 (ILMON1): what a provider declares about its own monitoring,
# on ILMON, a key beside ILCAPS. BOUNDS and LIMITS: it runs 9.11's items 1
# and 2 itself. OWNATT: its attitude is from sensors of its own, not the
# source that writes the display's. OWNADC: its altitude and vertical speed
# are from an air-data transducer of its own. OWNSTATIC: that transducer is
# on a static source of its own, not the airplane's one static line.
# INERTIALV: it checks its air data against a vertical speed no air pressure
# moves. SIM: it is a simulator's. A provider that writes nothing on ILMON
# brings nothing.
BOUNDS, LIMITS, OWN_ATT, OWN_ADC, OWN_STATIC, INERTIAL_V, SIM = (
    "BOUNDS", "LIMITS", "OWNATT", "OWNADC", "OWNSTATIC", "INERTIALV", "SIM")
MON = (BOUNDS, LIMITS, OWN_ATT, OWN_ADC, OWN_STATIC, INERTIAL_V, SIM)    # ILMON's vocabulary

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
VS_MAX = 30000          # fpm, VSSEL's range: the grammar's, not a limit
IAS_MAX = 999.9         # kt, IASSEL's range
# VSLIM1 (section 9.11 item 2): the most a vertical speed may be, down and
# up, fpm. Bill's defaults (2026-12-28: "2,500 fpm down and 4,000 fpm up",
# the climb for jets) until the aircraft profile states the airplane's
# (VSLIM2). The guidance computer holds what it selects and sends inside
# them; an inner loop refuses a VS target outside them and, at attitude
# level, holds its own vertical speed inside them (``Bounds``).
VS_LIMITS = (-2500, 4000)
# VSLIM2b: the aircraft profile's limits, as makerplane-data's config-pull
# writes them among the top-level preferences (VSLIM2): (preference, least,
# most), each a positive magnitude, fpm, down then up. One missing, not a
# number or outside its range is VSLIM1's default, so a bad file never
# widens a limit past it. The descent floor is 2,000 (Safety and
# Compliance, AER-9308): below it, ``_limit_target`` would cap FGCSPD's
# idle underspeed-protection descent, so a lower floor needs an exemption
# there and in the VS refusal first.
VS_LIMIT_PREFS = (("ap_max_descent_fpm", 2000, 2500), ("ap_max_climb_fpm", 500, 4000))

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


def resolve_vs_limits(preferences, log, who):
    """The vertical-speed limits in effect, ``(down, up)`` fpm: the
    profile's ``ap_max_descent_fpm`` and ``ap_max_climb_fpm`` from the
    top-level ``preferences``, each else VSLIM1's default. Logs, as ``who``,
    one line naming each limit and where it came from, and a warning for a
    value it would not take."""
    limits, said = [], []
    for (name, least, most), default, way in zip(VS_LIMIT_PREFS, (-VS_LIMITS[0], VS_LIMITS[1]),
                                                 ("down", "up")):
        raw = (preferences or {}).get(name)
        value, source = default, "default"
        if raw is not None and str(raw).strip() != "":
            try:
                x = None if isinstance(raw, bool) else float(raw)
            except (TypeError, ValueError):
                x = None
            if x is not None and math.isfinite(x) and least <= x <= most:
                value, source = x, "profile"
            else:
                log.warning("{0}: preference {1} {2!r} is not a rate of {3} to {4} fpm; "
                            "using {5:,g}".format(who, name, raw, least, most, default))
        limits.append(value)
        said.append("{0:,g} fpm {1} ({2})".format(value, way, source))
    log.info("{0}: VS limits {1}".format(who, ", ".join(said)))
    return (-limits[0], limits[1])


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


def declared(text):
    """The words of ``MON`` an ``ILMON`` text declares (section 9.13). None,
    "" or a word outside the vocabulary declares nothing: a provider is
    credited only with what it says in words the guidance computer knows."""
    return frozenset(w for w in str(text or "").split(",") if w in MON)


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
# The bounds and limits of an attitude-level provider (section 9.11)
# --------------------------------------------------------------------------
# Item 1, the bounds, from the targets the provider is still sent. Each trip
# lets go of both axes, which the guidance computer shows as an AUTO
# disconnect. All numbers are proposals for decision D5.
PAST_LIMIT_FT = 100.0   # altitude: past a VS target's limit by this,
FROM_ALT_FT = 200.0     # or this far from an ALT target or a VS 0's limit
                        # (7.2's hold row),
AWAY_FPM = 50.0         # still moving away at more than this, judged from
ARREST_LAG_S = 3.0      # this long after the vertical target changes, plus
ARREST_FPM_S = 193.0    # the time to stop the rate it had then at this
                        # (0.1 g): a target that comes back far away (ALT
                        # after the speed bound's glide) is not a bust
RATE_OFF_FPM = 1000.0   # rate: this far from what the held VS target asks,
RATE_OFF_S = 10.0       # for this long
RATE_CLOSING_FPM_S = 100.0  # not timed while the error closes this fast (0.05 g),
RATE_CLOSING_S = 1.0        # over this long
RATE_TAU_S = 5.0        # what a VS target asks near its limit: the gap over
                        # this (doc/own_inner_loop.md section 3, step 1)
AWAY_BANK_DEG = 5.0     # lateral: banked this far away from the target,
AWAY_GROW_DEG = 10.0    # the error growing by this,
AWAY_S = 5.0            # over this long, banked away throughout
BANK_MARGIN_DEG = 3.0   # bank: a command at most the limit plus this
# Item 2, the limits that trust no command.
PITCH_LIMITS = (-10.0, 15.0)    # deg
N_BAND = (0.2, 0.2)             # g up and down, about the turn's 1/cos(bank)
N_RECOVERY = (0.5, 0.3)         # g up and down about 1 g, in a recovery
RECOVERY_BANK = 45.0            # the recovery starts outside PITCH_LIMITS or past this bank,
RECOVERY_OUT = (-8.0, 13.0)     # and ends once inside these
RECOVERY_OUT_BANK = 40.0        # and this
RECOVERY_OUT_S = 2.0            # for this long
UNLOAD_BANK = 30.0              # in a recovery, no pull past 1 g beyond this bank
ROLL_SLEW = 10.0                # deg/s: a bank command grows no faster
                                # (the guidance computer's roll is 5, ROLLIN1)
SLOW_TAS_KT = 50.0              # the pitch rates are taken at no less than this
PITCH_STEP_DEG = 1.5            # a pitch command may lead the slew by this: the
                                # law's lead steps it about 1 deg at a rate change
VS_LIMIT_MARGIN_FPM = 250.0     # the provider's rate limit is VS_LIMITS plus this, so
                                # the guidance computer's law flying a selection at
                                # the limit is not clipped
SPEED_YIELD_KT = 1.0            # the descent limit yields while the TAS is more than
                                # this below the highest since its clip began: a sink
                                # the nose did not make (a wave, at the speed bound's
                                # minimum); a rate threshold leaked a slow, steady bleed
                                # (S&C and AERO on #827)
SPEED_YIELD_S = 2.0             # the clip's episode ends once the command has been
                                # back above the limit this long
FPM_PER_KT = 101.269

# Said on ILMSG when they clip: a command outside a limit is a wrong one. A
# rate clip is only logged: the guidance computer's own shaping (an ALT or
# LVL arrest at 0.25 g) can pass the 0.2 g band until ATTLAW2 moves it
# inside (section 3.6.4).
LIMIT_CLIPS = ("bank", "pitch", "descent rate", "climb rate")

PAST_ALTITUDE = "Past selected altitude"
RATE_FAR = "Rate far from target"
TURNING_AWAY = "Turning away from target"
AIR_DATA_LOST = "Air data lost"


class Own(collections.namedtuple("Own", "alt vs heading track pitch bank tas geo",
                                  defaults=(None,))):
    """The provider's own state, from its own sensors, never the bus's
    (section 9.11, item 1, "Air data"): altitude, ft indicated on the
    pilot's ``BARO``; vertical speed, fpm, from the same air data; heading
    and track, deg true; pitch and bank, deg; TAS, kt; and ``geo``, a
    vertical speed no air pressure moves (inertial or GPS), fpm, the
    air-data check's reference. A value the provider cannot read is None,
    and the bound that needs it is not judged."""

    __slots__ = ()


class Bounded(collections.namedtuple("Bounded", "pitch bank why clipped")):
    """``Bounds.fly``'s answer: the command to fly, the reason to let go of
    both axes (``""`` for none) and the names of the limits that clipped the
    command this cycle."""

    __slots__ = ()


def _sign(x):
    return (x > 0) - (x < 0)


def _wrap180(deg):
    return (deg + 180.0) % 360.0 - 180.0


def _slew(prev, want, up, down):
    return prev + max(-down, min(up, want - prev))


class Bounds:
    """Section 9.11 items 1 and 2, for one engagement of an attitude-level
    provider. A wrong law, not a wrong target, is what they catch: the
    guidance computer's targets are still sent, and here they bound the
    pitch and bank it commands, as a target-level provider's own law did.

    ``pitch`` and ``bank`` are the attitude at engage: the command is slewed
    from there. ``pitch_axis`` and ``roll_axis`` say which axes are flown at
    attitude level; the other axis's bounds are not judged (its provider
    flies its targets). ``fly`` takes each cycle's command, the targets held
    (``Target`` or None) and the provider's ``Own`` state, and returns a
    ``Bounded``.

    - **Altitude.** More than ``PAST_LIMIT_FT`` past a ``VS`` target's limit
      in the direction of its rate, or ``FROM_ALT_FT`` from an ``ALT``
      target or a ``VS 0``'s limit, which it holds, still moving away:
      ``PAST_ALTITUDE``. Judged from ``ARREST_LAG_S`` after the target
      changes, plus the time to stop the rate it had then at
      ``ARREST_FPM_S``: the speed bound hands ALT back with the airplane
      far below it and still descending.
    - **Rate.** The vertical speed ``RATE_OFF_FPM`` from what the held
      ``VS`` target asks for ``RATE_OFF_S``: its rate, or less near its
      limit, as a target-level provider flies it, and no more than the
      pitch limits fly at this TAS: ``RATE_FAR``. The time is paused, not
      reset, while the error closes at ``RATE_CLOSING_FPM_S`` or faster, so a
      law flying a large change at 0.1 g is not released on the way, and a
      rate swinging far off the target still is.
    - **Lateral.** Banked more than ``AWAY_BANK_DEG`` away from the held
      ``HDG`` or ``TRK`` target for ``AWAY_S``, the error from it having
      grown by more than ``AWAY_GROW_DEG`` over that time:
      ``TURNING_AWAY``. Heading for ``HDG``, track for ``TRK``, measured
      against the target as it is now.
    - **Air data.** The provider's own VS against its own ``geo``, through
      the same check the guidance computer runs beside it
      (``fixgw.plugins.guidance.monitor.AirData``, ATTLAW2): the two
      changes of VS over 5 to 15 s disagreeing by more than 300 fpm for 1 s
      is ``AIR_DATA_LOST``, its numbers in ``air_why`` for the log. A
      frozen static port flagged valid would otherwise freeze the bounds
      with the law. Its reference starts on the provider's own VS
      (AIRLAG1). Pitch is not an input: a
      pitch-against-VS check tripped on a deceleration and after a
      nose-high LVL as the angle of attack changed (S&C and AERO on #801).
      With no ``geo``, no check.
    - **Bank.** The command at most the lateral target's limit plus
      ``BANK_MARGIN_DEG``, continuous at the limit. Past the limit, or in a
      recovery, a command of the other sign is held within
      ``BANK_MARGIN_DEG`` of level: a real recovery only reduces the bank.
      A growing bank command moves no faster than ``ROLL_SLEW``; a falling
      one is not slowed.
    - **Pitch.** The command within ``PITCH_LIMITS``, and moved no faster
      than the pitch rate of ``N_BAND`` at this TAS (``q = dn g / TAS``, on
      the command); the command may lead that slew by ``PITCH_STEP_DEG``,
      the law's own lead step. In a recovery (pitch outside ``PITCH_LIMITS`` or a bank
      past ``RECOVERY_BANK``, until both are inside ``RECOVERY_OUT`` and
      ``RECOVERY_OUT_BANK`` for ``RECOVERY_OUT_S``) the rates are
      ``N_RECOVERY``'s, and no faster nose up at all past ``UNLOAD_BANK``:
      unload, roll level, then pull. The recovery's rates hold past its
      exit until the command has caught up. From an attitude outside the limits
      the command starts at the attitude and moves toward them, never held
      at the limit on the way.
    - **Vertical speed** (VSLIM1). The command within the pitch that flies
      ``vs_limits`` plus ``VS_LIMIT_MARGIN_FPM`` at the angle of attack the
      airplane has now (its pitch less its path, from its own VS and TAS),
      inside ``PITCH_LIMITS``. A clip, never a release: the slews above
      still move the command, so it never pulls faster than the band or the
      recovery, nor at all past ``UNLOAD_BANK`` in a recovery, and a dive
      pressed into LVL is only pulled toward the limit, never let go. The
      descent limit yields while the TAS is more than ``SPEED_YIELD_KT``
      below the highest it has been since the clip began: a wrong law's dive
      gains speed, and a sink the nose did not make (a downdraft, flown at
      the speed bound's minimum) must not be met by a pull that bleeds it.
      The episode ends once the command has been back above the limit for
      ``SPEED_YIELD_S``; a clip that resumes after a yield inside it is
      logged, not said.
    """

    def __init__(self, pitch, bank, now, pitch_axis=True, roll_axis=True, vs_limits=VS_LIMITS):
        self.pitch_axis, self.roll_axis = pitch_axis, roll_axis
        self.vs_limits = (float(vs_limits[0]), float(vs_limits[1]))
        self.out = (float(pitch), float(bank))      # the command as last flown
        self.track_p = float(pitch)                 # the pitch slew's own place
        self.at = now
        self.vert = None            # the vertical target last judged
        self.vert_judged = now      # when the altitude bound judges it from
        self.rate_off = None        # s timed far from the target, not closing
        self.rate_last = None       # the last cycle that was timed
        self.rate_hist = collections.deque()    # (time, rate error) over RATE_CLOSING_S
        self.band_held = False      # the recovery's rates, held until the slew arrives
        self.slewing = False        # the last pitch command was rate-clipped
        self.away_since = None      # since when banked away from the target
        self.lat_verb = None
        self.track = collections.deque()    # (time, heading, track)
        self.air = None             # the air-data check, from the first cycle
        self.air_why = ""           # its text when it last judged a loss
        self.recovering = False
        self.inside_since = None
        self.clip_peak = None       # the highest TAS since the descent clip began
        self.clip_out = None        # since when the command is back above the limit
        self.clip_yielded = False   # the descent clip yielded in this episode

    # ------------------------------------------------------------------
    # The bounds (item 1)
    # ------------------------------------------------------------------
    def _altitude(self, vert, own, now):
        if vert is None or vert.verb not in ("ALT", "VS") or own.alt is None or own.vs is None:
            return ""
        if vert != self.vert:
            self.vert = vert
            self.vert_judged = now + ARREST_LAG_S + abs(own.vs) / ARREST_FPM_S
        if now < self.vert_judged:
            return ""
        rate, limit = (0, vert.values[0]) if vert.verb == "ALT" else vert.values
        off = own.alt - limit
        # VS 0 holds its limit as ALT holds its altitude, and is judged so:
        # LVL's is where its arrest is expected to stop, and the airplanes
        # differ from that by more than 100 ft (ATTSIM1's SR22 went 70 ft past
        # it from ATTX1's hand-over).
        past = abs(off) > FROM_ALT_FT if rate == 0 else off * _sign(rate) > PAST_LIMIT_FT
        return PAST_ALTITUDE if past and own.vs * _sign(off) > AWAY_FPM else ""

    def _rate(self, vert, own, now):
        if vert is None or vert.verb != "VS" or own.alt is None or own.vs is None:
            self.rate_off = self.rate_last = None
            self.rate_hist.clear()
            return ""
        rate, limit = vert.values
        gap = limit - own.alt
        if gap * rate <= 0:
            want = 0.0          # at or past the limit: the altitude bound's
        else:
            want = _sign(rate) * min(abs(rate), abs(gap) / RATE_TAU_S * 60.0)
        if own.tas is not None:
            # No more than the pitch limits can fly: VS 4,000 at 110 kt is
            # about 2,950 fpm at +15 deg, flown right.
            v = own.tas * FPM_PER_KT
            lo, hi = PITCH_LIMITS
            want = max(v * math.sin(math.radians(lo)), min(v * math.sin(math.radians(hi)), want))
        err = abs(own.vs - want)
        hist = self.rate_hist
        hist.append((now, err))
        while len(hist) > 1 and hist[1][0] <= now - RATE_CLOSING_S:
            hist.popleft()
        t0, e0 = hist[0]
        closing = (e0 - err) / (now - t0) if now - t0 >= RATE_CLOSING_S - 1e-6 else None
        # Closing on the target as a law flies a large change (VS 0 to 4,000
        # at 0.1 g takes 21 s) pauses the 10 s; it resets only once the rate
        # is back inside. Reset while closing, a rate oscillating far off the
        # target closed for part of each swing and was never released (S&C on
        # AER-9203). A rate that stays off, or goes further off, is timed from
        # its first second: timing from the target's change released a wrong
        # law in LVL 2.6 s later.
        if err <= RATE_OFF_FPM:
            self.rate_off = self.rate_last = None
            return ""
        if self.rate_off is None:
            self.rate_off = 0.0
        elif self.rate_last is not None:
            self.rate_off += now - self.rate_last
        timed = closing is None or closing < RATE_CLOSING_FPM_S
        self.rate_last = now if timed else None
        return RATE_FAR if self.rate_off >= RATE_OFF_S - 1e-6 else ""

    def _lateral(self, lat, own, now):
        if lat is None or lat.verb not in ("HDG", "TRK") or own.bank is None:
            self.away_since, self.lat_verb = None, None
            self.track.clear()
            return ""
        x = own.heading if lat.verb == "HDG" else own.track
        if x is None:
            return ""
        if lat.verb != self.lat_verb:
            self.lat_verb, self.away_since = lat.verb, None
            self.track.clear()
        self.track.append((now, x))
        while len(self.track) > 1 and self.track[1][0] <= now - AWAY_S:
            self.track.popleft()
        err = _wrap180(lat.values[0] - x)
        away = own.bank * err < 0 and abs(own.bank) > AWAY_BANK_DEG
        if not away:
            self.away_since = None
            return ""
        if self.away_since is None:
            self.away_since = now
        then_t, then_x = self.track[0]
        if now - self.away_since < AWAY_S or then_t > now - AWAY_S:
            return ""
        grown = abs(err) - abs(_wrap180(lat.values[0] - then_x))
        return TURNING_AWAY if grown > AWAY_GROW_DEG else ""

    def _air_data(self, own, now):
        if own.vs is None or own.geo is None:
            return ""
        if self.air is None:
            # One check, the guidance computer's, imported here because the
            # guidance package imports this module.
            from fixgw.plugins.guidance.monitor import AirData
            self.air = AirData(now)
        why = self.air.check(own.vs, now, geo=own.geo)
        self.air_why = why or ""
        return AIR_DATA_LOST if why else ""

    # ------------------------------------------------------------------
    # The limits (item 2)
    # ------------------------------------------------------------------
    def _recovery(self, own, now):
        if own.pitch is None or own.bank is None:
            return self.recovering
        lo, hi = PITCH_LIMITS
        if not lo <= own.pitch <= hi or abs(own.bank) > RECOVERY_BANK:
            self.recovering, self.inside_since = True, None
        elif self.recovering:
            lo, hi = RECOVERY_OUT
            if lo <= own.pitch <= hi and abs(own.bank) < RECOVERY_OUT_BANK:
                if self.inside_since is None:
                    self.inside_since = now
                if now - self.inside_since >= RECOVERY_OUT_S:
                    self.recovering, self.inside_since = False, None
            else:
                self.inside_since = None
        return self.recovering

    def _bank(self, bank, lat, own, recovering, dt, clipped):
        limit = (lat.values[1] if lat is not None and lat.verb in ("HDG", "TRK")
                 else BANK_MAX) + BANK_MARGIN_DEG
        lo, hi = -limit, limit
        b = own.bank
        if b is not None and (abs(b) > limit - BANK_MARGIN_DEG or recovering):
            lo = max(lo, min(0.0, b) - BANK_MARGIN_DEG)
            hi = min(hi, max(0.0, b) + BANK_MARGIN_DEG)
        want = max(lo, min(hi, bank))
        if want != bank:
            clipped.append("bank")
        prev = self.out[1]
        if want * prev < 0:
            prev = 0.0          # through level: the fall to 0 is not slowed
        if abs(want) > abs(prev):
            step = ROLL_SLEW * dt
            grown = prev + max(-step, min(step, want - prev))
            if grown != want:
                clipped.append("roll rate")
            want = grown
        return want

    def _yield(self, below, own, now):
        """True while the descent clip yields to the speed: ``below`` is the
        command under the limit's pitch this cycle. The reference is the
        highest TAS since the clip's episode began, so a slow, steady bleed
        trips it as surely as a fast one."""
        if not below:
            if self.clip_peak is not None:
                if self.clip_out is None:
                    self.clip_out = now
                elif now - self.clip_out >= SPEED_YIELD_S - 1e-6:
                    self.clip_peak, self.clip_out, self.clip_yielded = None, None, False
            return False
        self.clip_out = None
        self.clip_peak = own.tas if self.clip_peak is None else max(self.clip_peak, own.tas)
        if self.clip_peak - own.tas > SPEED_YIELD_KT:
            self.clip_yielded = True
            return True
        return False

    def _rate_pitch(self, own):
        """(lo, hi): the pitch that flies ``vs_limits`` plus the margin,
        down and up, at the angle of attack the airplane has now; None
        without its own VS, pitch and TAS. The rate is ``geo`` where the
        provider has one: a VSI lags (X-Plane's by about 1 s), and a lagged
        rate reads the path high as the nose goes down."""
        vs = own.geo if own.geo is not None else own.vs
        if vs is None or own.pitch is None or own.tas is None:
            return None
        v = max(SLOW_TAS_KT, own.tas) * FPM_PER_KT

        def path(fpm):
            return math.degrees(math.asin(max(-1.0, min(1.0, fpm / v))))
        alpha = own.pitch - path(vs)
        down, up = self.vs_limits
        return (alpha + path(down - VS_LIMIT_MARGIN_FPM), alpha + path(up + VS_LIMIT_MARGIN_FPM))

    def _pitch(self, pitch, own, recovering, band, dt, clipped, now):
        lo, hi = PITCH_LIMITS
        want = max(lo, min(hi, pitch))
        if want != pitch:
            clipped.append("pitch")
        rate = self._rate_pitch(own)
        if rate is not None:
            # Inside the pitch limits whatever the estimate: the rate limit
            # never asks for more than they allow. A command already moving
            # the nose back toward the limit (LVL pressed in a dive) is a
            # slower recovery, not a wrong command: logged, not said.
            below = want < rate[0]
            if self._yield(below, own, now):
                clipped.append("descent rate, yielding to the speed")
            elif below:
                clipped.append("descent rate, after yielding" if self.clip_yielded
                               else "descent rate" if pitch < own.pitch else "descent rate, recovering")
                want = min(hi, rate[0])
            elif want > rate[1]:
                clipped.append("climb rate" if pitch > own.pitch else "climb rate, recovering")
                want = max(lo, rate[1])
        tas = max(SLOW_TAS_KT, own.tas if own.tas is not None else SLOW_TAS_KT)
        q = math.degrees(9.80665 / (tas * 0.514444)) * dt     # deg per g this cycle
        up, down = N_RECOVERY if band else N_BAND
        if recovering and own.bank is not None and abs(own.bank) > UNLOAD_BANK:
            up = 0.0
        # The slew tracks the command at the band's rate; the command may
        # lead it by PITCH_STEP_DEG, so the law's own lead is not a clip.
        self.track_p = _slew(self.track_p, want, up * q, down * q)
        out = max(self.track_p - (PITCH_STEP_DEG if down else 0.0),
                  min(self.track_p + (PITCH_STEP_DEG if up else 0.0), want))
        if out != want:
            clipped.append("pitch rate")
        return out

    def fly(self, pitch, bank, lat, vert, own, now):
        dt = max(0.0, now - self.at)
        self.at = now
        why = ""
        if self.pitch_axis:
            why = (self._altitude(vert, own, now) or self._rate(vert, own, now)
                   or self._air_data(own, now))
        if self.roll_axis:
            why = why or self._lateral(lat, own, now)
        recovering = self._recovery(own, now)
        # The recovery's rates are held past its exit until the command has
        # caught up, as the guidance computer holds its own recovery slew
        # (3.6.4: the provider's limits enclose the law's shaping). Dropping
        # to the normal band mid-slew clipped the law's slew, and its
        # back-calculation stepped the command 2.7 deg at a time.
        self.band_held = recovering or (self.band_held and self.slewing)
        clipped = []
        p = (self._pitch(pitch, own, recovering, self.band_held, dt, clipped, now)
             if self.pitch_axis else pitch)
        self.slewing = "pitch rate" in clipped
        b = self._bank(bank, lat, own, recovering, dt, clipped) if self.roll_axis else bank
        self.out = (p, b)
        return Bounded(p, b, why, tuple(clipped))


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
    # ILMON1 (section 9.13): what it brings of its own monitoring, from
    # ``MON``, written on ILMON by name in the subclass's own file. Only what
    # is true of it as built: none declared is none credited.
    MON_WORDS = ()
    # What the guidance computer reads off the holder of the inner-loop keys
    # (ATTLAW1), each measured on the inner loop's own airplane:
    # ``CAPTURE_LAG_S``, its lag behind a moving altitude target, s (None:
    # the guidance computer's default, unless its config states one), and
    # ``BANK_OVERSHOOT``, the fraction of a commanded bank it flies past it.
    CAPTURE_LAG_S = None
    BANK_OVERSHOOT = 0.0
    # VSLIM1: the vertical-speed limits, (down, up) fpm. A ``VS`` target
    # outside them is refused, as a line that does not parse is, and at
    # attitude level the bounds hold the provider's own rate inside them.
    # ``_open`` sets the profile's on an enabled provider (VSLIM2b).
    VS_LIMITS = VS_LIMITS

    def _open(self):
        self.msg, self.msg_until = "", 0.0
        self.requests = queue.Queue()
        self.enabled = self._keys_present() and self._unheld() and self._claim()
        if not self.enabled:
            return
        self.VS_LIMITS = resolve_vs_limits(plugin.preferences, self.log, "%s: inner loop" % self.NAME)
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
            down, up = self.VS_LIMITS
            if verb == "VS" and not down <= tgt.values[0] <= up:
                raise command_line.Refused(("args", "rate"), "rate %d past %d to %d"
                                           % (tgt.values[0], down, up))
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

    def _bounds_start(self, own, now, axes):
        """A new engagement: the bounds and limits of section 9.11 from the
        attitude ``own`` has now, on the axes ``axes`` (a ``Levels``) flies
        at attitude level."""
        self._bounds = Bounds(own.pitch or 0.0, own.bank or 0.0, now,
                              pitch_axis=axes.pitch == ATTITUDE,
                              roll_axis=axes.roll == ATTITUDE,
                              vs_limits=self.VS_LIMITS)
        self._bounds_said = ()

    def _bounded(self, a, lat, vert, own, now):
        """The ``Attitude`` ``a`` through the bounds and limits (section
        9.11): ``(pitch, bank, why)``, ``why`` the reason to let go of both
        axes or ``""``. Every limit that starts to clip is logged once until
        the command is inside it again, and said on ILMSG if it is one of
        ``LIMIT_CLIPS``. The same
        code for every gateway-hosted provider."""
        b = self._bounds.fly(a.pitch, a.bank, lat, vert, own, now)
        fresh = tuple(c for c in b.clipped if c not in self._bounds_said)
        said = tuple(c for c in fresh if c in LIMIT_CLIPS)
        if said:
            self._say("Command clipped: " + ", ".join(said), now)
        if len(said) < len(fresh):
            self.log.info("%s: inner loop: command clipped: %s", self.NAME,
                          ", ".join(c for c in fresh if c not in said))
        self._bounds_said = b.clipped
        if b.why:
            if b.why == AIR_DATA_LOST:
                # The check's own numbers, which ILMSG has no room for (AIRLAG1).
                self.log.warning("%s: inner loop: air data lost: %s", self.NAME,
                                 self._bounds.air_why)
            self._say(b.why, now)       # the reason, over any clip said
        return b.pitch, b.bank, b.why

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
