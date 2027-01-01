#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The guidance computer, stage 1 (SITLAP1, AER-8434; fix-gateway#594),
#  NAV, stage 2 (SITLNAV1, AER-8624; fix-gateway#595), and the flight
#  director alone (FGCFD, AER-8622; fix-gateway#622); doc/flight_guidance.md,
#  BRF33.

"""The GA modes over a swappable inner loop.

The pilot asks on ``APCMD`` and sets ``HEADBUG``, ``ALTSEL`` and ``VSSEL``.
This module decides the modes and turns them into inner-loop requests on
``ILCMD`` (``fixgw.inner_loop``): a heading or track at a bank limit, and an
altitude or a vertical speed. It writes the autopilot state, flight director
and health keys of ``doc/autopilot_keys.md`` from what the inner loop reports
it is flying, never from what was asked.

Stage 1 flies AP, ROL, HDG, VS, ALT, the capture at ``ALTSEL``, LVL and DISC
(decision D3); FGCFD adds FD, stage 2 adds NAV (SITLNAV1) (``APCAPS``
``AP,FD,LVL,HDG,NAV,VS,ALT,DISC``), and ILOOP5 IAS at attitude level. The
monitor's alerts are FGCMON's.

The rules, each from the brief:

- **The mode shown is the mode taken** (section 7.1). A new lateral or
  vertical mode is annunciated only when the inner loop echoes its target
  on ``ILLAT`` or ``ILVERT``, and ``AP`` only when ``ILENG`` is true as well.
  A request not taken within ``take_s`` is refused on ``APMSG``, the mode
  before it is restored, and an engage that does not take is disengaged.
- **AP engages in ROL and VS** (sections 4.1, 4.2, D2): wings level, then
  the track it has; ``VS`` at the current rate to 100 fpm, written to
  ``VSSEL`` so the box shows what is flown, with ``ALT`` armed when
  ``ALTSEL`` lies ahead. Refused outside 45 deg of bank or 20 deg of pitch:
  "Out of limits: use LVL".
- **HDG** flies the bug, made true with ``MAGVAR``; a bug turned past 180 deg
  turns the way it moved (4.3). The bank limit is the lesser of 25 deg and
  standard rate at the true airspeed.
- **The capture** (4.4): in VS toward ``ALTSEL``, the rate commanded is the
  lesser of ``VSSEL`` and h / tau, tau twice the inner loop's measured lag
  (its ``CAPTURE_LAG_S``, or ``capture_lag_s``);
  ``APALTCAP`` is true until within 50 ft at under 200 fpm, then ``ALT`` at
  ``ALTSEL``. The vertical target never passes ``ALTSEL``. A changed
  ``ALTSEL`` cancels the capture; another vertical mode is refused during it,
  except ``ALT``.
- **ALT** holds the current indicated altitude to 10 ft as ``APALTREF``,
  never ``ALTSEL``.
- **IAS** (ILOOP5, 4.7) holds ``IASSEL`` on pitch at the pilot's power, on
  the speed protection's energy law (``speed.Hold``), offered only over an
  inner loop that flies our pitch and offers ``IAS``. The speed is held
  inside the protection's limits less their cautions ("IAS limited to 83
  kt"); with ``ALT`` armed the rate never goes away from ``ALTSEL``, a speed
  that costs is said ("IAS: add power", "IAS: reduce power"), and the
  capture is VS's. Refused, or dropped to VS at the rate it last held its
  speed at, never more than the rate now ("IAS lost: airspeed
  miscompare"), whenever the protection's
  cross-check cannot confirm the airspeed: IAS flies the pitot.
- **The vertical-speed limits** (VSLIM1; 9.11 item 2):
  the aircraft profile's ``ap_max_descent_fpm`` and ``ap_max_climb_fpm``
  from the top-level preferences (VSLIM2b), each else
  ``inner_loop.VS_LIMITS``, 2,500 fpm down and 4,000 up. A ``VSSEL``
  outside them is written back at the limit, and a VS engage at a rate past them engages at the limit, each
  said on ``APMSG`` ("VS limited to 2,500 fpm down"). Every vertical target
  sent, the speed protection's included, is held inside them.
- **NAV** (4.5) flies the navigator the HSI shows, through the ``GPSSRC``
  select outputs ``GPSCRS`` and ``XTRACK``: a course over ground
  ``TRK = DTK + clamp(k * XTK, -45, +45)``, made true with ``MAGVAR``, at the
  bank limit (``laws.nav_track``). The engine moves ``FPLCRS`` to the next
  leg's course at turn start and measures ``FPLXTK`` from the fly-by arc, so
  the law turns where the engine's turn starts and follows the arc the
  needle reads from; no turn rule lives here. Shown ``GPS``. Pressed near the
  path it engages at once; otherwise it arms (``APLATARM`` ``GPS``) over
  ROL, HDG or LVL, and captures within reach of the path, closing.
  Refused, or dropped to ROL wings level with ``APMSG`` "NAV lost: ...", with
  no guidance: ``GPSCRS``, ``XTRACK`` or ``FPLSTATE`` old, bad or failed;
  SUSP (VECTORS included), OBS, no active leg; FROM, past the last
  waypoint; no ``MAGVAR``. Never a held stale course. The MAP's suspend
  (``FPLSUSPMAP`` 1) is the one SUSP flown: FROM the MAP on the final
  course's extension, and on through Fly the missed (GOMISS3). Under ``GPSSRC`` 1
  (an external navigator) NAV is refused until decision D4 is ruled.
- **NAV on a VOR** (VORNAV1): NAV follows the source on the HSI,
  ``NAVSRC``. With NAV1 or NAV2 there it flies that radio's ``COURSE`` and
  ``CDI``, shown ``VOR``, by an angular law (``laws.vor_track``), holding
  the course through the station (``station.py``); never the GPS plan. A
  localizer, no VOR tuned or no course refuse or drop it, and so do a
  changed source and a retuned radio, "NAV lost: nav source changed" or
  "NAV lost: NAV1 retuned". A flag flown through is said while it lasts,
  "NAV1 flagged: holding course"; a supplemental receiver is coupled and
  said at the press (Bill, AER-6245).
- **LVL** (4.6) engages the autopilot if it is off and is never refused for
  being out of limits: the track re-taken until the bank is under 3 deg,
  then held; 0 fpm toward the altitude at the press, then the altitude
  where the climb or descent stopped. The 0 fpm target is fixed at the
  press: re-taken from the airplane, it followed a climb up (the SITL
  rehearsal, AER-8434), the F10 pattern of section 3.1. At attitude level
  it is where our own arrest is expected to stop, as the provider's
  altitude bound (9.11; ATTBOUND1).
  ``LVL`` stays on both axes until the pilot picks another mode.
- **A press toggles**: the active lateral mode cancels to ROL, the active
  vertical mode to the engage default.
- **The monitor's inputs** (7.2, 7.3): ``ROLL``, ``PITCH``, ``TRACK``, ``ALT``
  and ``VS``, from the EFIS's own sensors. ``AP``, ``LVL`` and every mode
  change are refused while one is old, bad, failed or not yet confirmed by a
  second write (the first-message rule), and while any of them has the inner
  loop's own plugin among its writers ("Monitor not independent"), and on
  an axis at attitude level while the inner loop declares on ``ILMON`` no
  bounds and limits, or no attitude of its own, unless it is a simulator's
  (ILMON1, section 9.13; Bill, 2026-12-28). Engaged,
  a lost input is said on ``APMSG``, raises ``AP MISTRACK`` ("Monitor
  lost"), and the autopilot stays on.
- **The monitors as alerts** (FGCMON; 7.2, 9.5, 9.6): ``APMISTRK``,
  ``APMISCMP`` and ``APLIMIT``, the verdicts CAS raises ``AP MISTRACK``,
  ``AP MISCOMPARE`` and ``AP LIMIT`` from (``monitor.py``). Only ``AP
  LIMIT`` disengages, and it stops ``APHBEAT`` until the disconnect is
  acknowledged, so the clutch driver drops power even if the inner loop
  ignores the disengage. ``APHBEAT`` is bumped only at the end of a cycle
  that ran: a hung cycle, a lost quorum lead or a stopped plugin stop it
  too. A lost input does not: the monitors ran and said so (7.3).
- **AP TRIM** (APTRIM1; 9.9, D8): ``APTRIM``, the way to trim while the
  autopilot holds a steady pitch effort (``ILPEFF``), which CAS raises
  ``AP TRIM`` from (``trim.py``). A caution: it refuses nothing and holds
  no disconnect.
- **Disengage**: ``AP`` while engaged and ``DISC`` are the pilot's
  (``APDISC`` ``PILOT``). The inner loop dropping out (``ILENG`` false), its
  keys going old (the link), or a change of quorum leader are ``AUTO``
  (section 2: "Lane change"). An inner loop found engaged that this computer
  did not engage is disengaged too.
- **The flight director** (section 5, row FGCFD). ``FD`` with the autopilot
  off turns it on in ``ROL`` and ``VS`` at the current rate, synced to
  ``VSSEL``, as ``AP`` engages (D2; AC 25.1329-1C para 28a(1)(e)), and
  ``FD`` again turns it off. With the autopilot off the modes are taken by
  our own laws at once, and the bars are those laws' commands: bank from the
  heading or track error, pitch from a flight path law that holds the rate
  as the speed changes (``laws.fd_roll``, ``laws.fd_pitch``; ATTLAW1). The
  bank leaves room for what the inner loop flies past it, and the capture's
  lag is the inner loop's own. ``AP`` with the flight
  director on engages into its modes and targets (para 27a(6)); an engage
  turns the flight director on, it stays on while the autopilot is engaged,
  and it stays on in the same modes after a disconnect. Engaged, the bars
  are the inner loop's commands, and the same laws run beside them: more
  than 10 deg apart for 3 s is a mistrack (section 7.2's last row).
- **The attitude level** (section 3.6; ATTKEYS1, D10). The level of each
  axis is picked at engage from ``ILCAPS``: attitude where ``PATT`` or
  ``RATT`` is offered, else the inner loop's own law to the targets. At
  attitude level the same laws' pitch and bank go on ``ILPCMD`` and
  ``ILRCMD`` every cycle while engaged or engaging, ``ILPCMD`` first, and
  the inner loop flies them: there the bars and the autopilot are one law.
  A command is written only from inputs sampled within ``LAW_AGE_S``; with
  none, the inner loop lets go after ``ATT_LOSS_S``, an automatic
  disconnect. The targets still go, so the mode shown is still the mode
  taken. A change of the level offered on an engaged axis, or of the inner
  loop that holds the keys, is an automatic disconnect, "Inner loop
  changed": never a hand-over in flight.
- **The law's protections** (3.6.4, ATTLAW2), moved with it from the inner
  loop: anti-windup against our clamp and the inner loop's, its clip seen
  on ``ILPITCH`` and the trim back-calculated to it; the slews, 0.2 g for a
  speed bound and the recovery's +0.5 / -0.3 g outside the engage envelope;
  unload, roll level, then pull, banked past 30 deg in LVL or the recovery;
  ALT's entry clamp; and the air-data response check, which disconnects
  with "Air data lost" while our law flies the pitch. With the flight
  director on alone the same check takes its bars away, with "Air data
  lost", and keeps its modes (FDAIR1).
- **Only the quorum leader** reads requests, commands and writes.

Nothing here names the inner loop's own modes, commands or parameters:
``tools/check_guidance_imports.py`` fails if it does.
"""

import collections
import math
import time

from fixgw import autopilot, inner_loop, plugin
from fixgw.autopilot import STATE_KEYS, Adapter, Notice, holder_of
from fixgw.autopilot_names import REQUESTS
from fixgw.inner_loop import ATTITUDE, Target, echoes, parse_target, request_line
from fixgw.plugins.guidance import laws
from fixgw.plugins.guidance.monitor import (AirData, Arrest, Compare, Envelope, Lateral,
                                            Miscompare, Recovery, Response, Vertical)
from fixgw.plugins.guidance import speed
from fixgw.plugins.guidance import tiers
from fixgw.plugins.guidance import trim
from fixgw.plugins.guidance.station import CONE_S, Station

# What stages 1 and 2, FGCFD and ILOOP5 fly (section 6), in REQUESTS order.
BUILT = ("AP", "FD", "LVL", "HDG", "NAV", "IAS", "VS", "ALT", "DISC")

# The EFIS's own sensors the monitor reads (section 7.2).
MONITORED = ("ROLL", "PITCH", "TRACK", "ALT", "VS")
INPUTS = MONITORED + ("HEAD", "TAS", "IAS", "MAGVAR")
# ATTLAW1: the flight path from an inertial source, when one writes it. Optional.
PATH_KEY = "VPATH"
# ATTLAW2: the air-data check's reference where no VPATH is written. Optional.
ANORM_KEY = "ANORM"
# AIRLAG1: with it, the acceleration along the body that ANORM alone leaves out. Optional.
ALONG_KEY = "ALONG"
# ATTLAW2: ILPITCH is judged against every command written this long ago:
# the oldest command a provider may still fly (3.6.1), and ArduPlane's
# NAV_CONTROLLER_OUTPUT echo comes at 5 Hz, up to 1 s old (AERO on #801: a
# 0.3 s late echo read as a clip and the law limit-cycled).
ECHO_S = inner_loop.ATT_LOSS_S
TARGET_KEYS = ("HEADBUG", "ALTSEL", "VSSEL", "IASSEL")
# Section 3.6.1, with AERO's review of fix-gateway#792: the attitude
# command's feedback states, each written within inner_loop.LAW_AGE_S; HEAD
# in HDG and VPATH while the law reads them, and IAS while it shapes the
# command (a speed bound flown, IAS, or NAV's bank floor open). TRACK and TAS need
# only be alive, written within inner_loop.ATT_LOSS_S: GPS track may come at
# 1 Hz and feeds the outer loop on bank, and TAS is a gain. The navigator's
# course and cross-track keep their own validity (4.5); MAGVAR is not a
# measurement.
LAW_KEYS = ("ROLL", "PITCH", "ALT", "VS")
LIVE_KEYS = ("TRACK", "TAS")
# The modes whose lateral target moves by design: NAV, whose
# intercept winds back toward the course. The moving-target rule is theirs
# alone; HDG keeps the hold rule (Bill, AER-8623, 2026-12-22).
MOVING_TARGET_MODES = ("GPS", "VOR")
# The lateral modes NAV produces (section 4.5): GPS on the flight plan, VOR
# on a VOR radio (VORNAV1).
NAV_MODES = ("GPS", "VOR")
# The monitors' verdicts and the heartbeat (FGCMON), the speed
# protection's (FGCSPD) and the out-of-trim sensing's (APTRIM1);
# database/guidance.yaml.
MONITOR_KEYS = ("APMISTRK", "APMISCMP", "APLIMIT", "APHBEAT", "APSPD", "APTRIM")
# The speed protection's second sources (section 9.7). Optional: a database
# without one has that source missing, and the protection says so.
SPEED_KEYS = ("GS", "WINDSPD", "WINDDIR", "AOA")
HBEAT_MAX = 2147483647
# NAV's navigator (section 4.5, D4): the GPSSRC select outputs, and the
# engine's state. Optional: with any of them missing from the database NAV
# is not offered, and the rest flies.
NAV_KEYS = ("GPSSRC", "GPSCRS", "XTRACK", "GPSTF", "FPLSTATE", "FPLPHASE", "GS")
FPL_LEG, FPL_DIRECT, FPL_SUSP, FPL_OBS = 1, 2, 3, 4      # FPLSTATE
PHASE_HEADING = "HEADING"                               # FPLPHASE on a coded heading leg (MISSHDG1)
TURNS = {"R": 1, "L": -1}                               # FPLTURN
HDG_CONFIRM_DEG = 0.5   # a heading leg's course read the same on two cycles to within this
TF_TO, TF_FROM = 1, 2                                   # GPSTF, TOFROM
# VORNAV1: the source on the HSI and the NAVSRC select's outputs. Optional:
# without them NAV flies the GPS, as before NAVSRC was read.
VOR_KEYS = ("NAVSRC", "COURSE", "CDI", "CDIV", "TOFROM", "NAVTYPE")
NAVSRC_RADIOS = (0, 1)                                  # NAV1, NAV2; 2, 3 are GPS
NAV_VOR, NAV_LOC, NAV_BC = 1, 2, 3                      # NAVTYPE

TAKE_S = 2.0            # section 7.1: two heartbeats, four sends
SEND_S = 0.5            # section 2: requests at 2 Hz
REFRESH_S = 0.5         # an unchanged state key is rewritten this often
CAPTURE_LAG_S = 5.8     # AFC8b, the SR22 under SITL (section 4.4)
CAPTURE_DONE_FT = 50.0
CAPTURE_DONE_FPM = 200.0
OVERSHOOT_WATCH_S = 30.0
ENGAGE_BANK_DEG = 45.0  # section 4.2: outside this, use LVL
ENGAGE_PITCH_DEG = 20.0
LEVEL_VS_FPM = 100.0    # LVL: the climb or descent has stopped
HDG_REWATCH_DEG = 5.0   # a heading sent this far from the last is a new turn
DISENG_GRACE_S = 3.0    # after a DISENG, the inner loop's ILENG may lag this long
IAS_HELD_KT = 2.0       # ILOOP5: IAS is on its speed this close, with the sources agreeing

Snapshot = collections.namedtuple("Snapshot", "mode trk_hold turn_dir vs_zero_alt")
# NAV's guidance this cycle. ``mode`` GPS or VOR; ``dtk`` the desired track
# or the VOR course, true deg; ``xtk`` nm right of the path on a GPS, deg
# right of the course on a VOR; ``gs`` kt (TAS when GS is invalid), GPS only.
# ``src`` names the source (the mode, and the radio's slot and frequency),
# so a change of either while NAV flies is seen. A VOR's ``tf`` is TO/FROM,
# and ``flag`` why its signal is not good this cycle, or None: flown through
# only as the station passage allows (station.py). ``heading`` (MISSHDG1):
# the engine's leg is a coded heading, ``dtk`` that heading made true and
# ``xtk`` None; ``turn`` +1 or -1 while its coded turn is owed, else None;
# ``confirmed`` False while that heading has not been read the same on two
# cycles (the read may straddle an edge of the leg): it is then neither flown
# nor said, and the last target is held (Architecture, #908).
Nav = collections.namedtuple("Nav", "mode dtk xtk gs src tf flag heading turn confirmed",
                             defaults=(False, None, True))


def gps_nav(dtk, xtk, gs):
    return Nav("GPS", dtk, xtk, gs, ("GPS", None, None), None, None)


class Pending:
    """A request waiting for the inner loop to take it (section 7.1)."""

    def __init__(self, what, now, take_s, before):
        self.what, self.at, self.deadline = what, now, now + take_s
        self.before = before


class Guidance(Adapter):
    """The guidance computer. ``parent`` is the plugin (db_read / db_write /
    db_get_item / db_callback_add / db_callback_del / quorum / log);
    ``clock`` a monotonic clock in seconds, replaceable for tests. ``tick``
    runs the laws once; the plugin calls it at 10 Hz."""

    NAME = "guidance"
    PROVIDES = STATE_KEYS
    NEEDS = ((inner_loop.CMD_KEY,) + inner_loop.ATT_KEYS + inner_loop.STATE_KEYS + INPUTS
             + TARGET_KEYS + MONITOR_KEYS)

    def __init__(self, parent, config=None, clock=time.monotonic):
        config = config or {}
        self.parent = parent
        self.log = parent.log
        self.clock = clock
        self.bank_max = float(config.get("bank_max_deg", laws.BANK_MAX_DEG))
        self.std_rate = float(config.get("standard_rate_dps", laws.STD_RATE_DPS))
        # ATTLAW1: the capture's lag is the inner loop's (its CAPTURE_LAG_S),
        # unless the config states one (``tau``).
        lag = config.get("capture_lag_s")
        self.capture_lag = float(lag) if lag not in (None, "") else None
        self.take_s = float(config.get("take_s", TAKE_S))
        # ILMON1 (section 9.13): the installation's monitoring tier, once,
        # from the config; what the inner loop declares is held against it
        # at each engage, and what is short is said (tiers.py).
        self.tier = tiers.tier(config.get("monitoring_tier"))
        self.mon_status = None      # the status line from the last engage
        self.lvl_engages = bool(config.get("lvl_engages", True))
        self.nav_lookahead = float(config.get("nav_lookahead_s", laws.NAV_LOOKAHEAD_S))
        # VORNAV1: the angular law's gain, and the station passage's longest
        # hold (station.py).
        self.vor_gain = float(config.get("vor_gain", laws.VOR_GAIN))
        self.vor_cone_s = float(config.get("vor_cone_s", CONE_S))
        self.no_airspeed_bank = float(config.get("no_airspeed_bank_deg", laws.NO_AIRSPEED_BANK_DEG))
        # ROLLIN1: the roll command's rate outside LVL; 0 sends the mode's
        # target as it is, and the inner loop rolls at its own rate.
        self.roll_rate = max(0.0, float(config.get("roll_rate_dps", laws.ROLL_RATE_DPS)))
        # NAV's bank may rise to this where standard rate is less, so the
        # inner loop is allowed the bank of the engine's fly-by arc (the
        # flightplan plugin's turn_bank_deg, 15), but only as far as the
        # stall gate allows (Bill, 2026-12-22, AER-8624; reviews AER-8655
        # and AER-8656). 0, the default, keeps HDG's rule. The floor needs
        # a stall speed, the stated one or the profile's, never a shipped
        # default (_stall_speed).
        self.nav_bank_floor = float(config.get("nav_bank_floor_deg", 0.0))
        # The stall speed and margin are one setting each, shared by the
        # floor's gate and the speed protection (FGCSPD), so the two agree on
        # how near the stall the airplane is. The floor's names still work.
        vs = config.get("stall_vs_kias", config.get("nav_floor_vs_kias"))
        self.nav_floor_vs = float(vs) if vs not in (None, "") else None
        if self.nav_floor_vs is not None and self.nav_floor_vs <= 0:
            self.log.warning("guidance: stall_vs_kias %s is not a speed: ignored", vs)
            self.nav_floor_vs = None
        self.nav_floor_k = float(config.get("stall_k", config.get("nav_floor_k", laws.STALL_K)))
        if self.nav_bank_floor > 0:
            if self.nav_floor_k < laws.NAV_FLOOR_K_MIN:
                self.log.warning("guidance: nav_floor_k %.2f is below %.1f: floor off",
                                 self.nav_floor_k, laws.NAV_FLOOR_K_MIN)
                self.nav_bank_floor = 0.0
        self.speed = speed.Speed(self.nav_floor_k)
        # Section 9.9, D8: AP TRIM. The limits are design choices (trim.py).
        self.trim = trim.Trim(
            raise_pct=float(config.get("trim_effort_pct", trim.RAISE_PCT)),
            raise_s=float(config.get("trim_hold_s", trim.RAISE_S)),
            clear_pct=float(config.get("trim_clear_pct", trim.CLEAR_PCT)))
        self.trim_state = trim.NONE
        self.spd = speed.OFF        # this cycle's verdict
        self.spd_hold = None        # "min" or "max" while a bound is flown
        self.spd_sent = None        # spd_hold as of the last send
        self.spd_said = None        # what APMSG last said about the speed
        self.spd_off = None         # why the protection is off, logged once
        self.spd_why = None         # why a side of it is off, this cycle
        self.spd_sides = None       # spd_why as last logged, once an engage
        self.gate_ias = None        # the stall gate's IAS (laws.ias_for_gate)
        self.gate_t = None
        self.floor_open = False
        self.floor_note = None      # the last profile complaint logged
        self.pilot_disc_s = float(config.get("pilot_disc_s", self.pilot_disc_s))
        # VSLIM1: (down, up) fpm. The inner loop holds the same, on its own.
        # The profile's, from the preferences (VSLIM2b), never a connection's.
        self.vs_limits = inner_loop.resolve_vs_limits(plugin.preferences, self.log, "guidance")
        self.vs_clipped = None      # a target's rate held at a limit, logged once
        self.trust = {}             # key -> [timestamp, writes since valid]
        self.fd = False             # the flight director on (FDENG)
        self.fd_cmd = None          # (roll, pitch) from our own laws
        self.vlaw = None            # ATTLAW1: (rate wanted as slewed, its path lagged, trim, at)
        # ATTLAW2: the protections that moved with the law (3.6.4).
        self.band = laws.RecoveryBand()     # the recovery, keyed on the state
        self.slew_g = None          # the recovery's (up, down) g, held until the slew arrives
        self.slew_aim = None        # the mode and target it was held for
        self.pull_in = 1.0          # after an unload, the slew's share, rising over PATH_LEAD_S
        self.entry = None           # ALT's entry clamp: (target, clamp fpm or None)
        self.att_sent = collections.deque()     # (at, ILPCMD) written within ECHO_S
        self.clip = 0.0             # the inner loop's clip this cycle, deg
        self.clip_seen = collections.deque()    # (at, ILPITCH) while one clip lasts
        self.first_cmd_at = None    # when this engagement's first ILPCMD went
        self.air = None             # AirData while engaged at attitude level in pitch
        self.fd_air = None          # FDAIR1: AirData while the flight director is on alone
        self.fd_air_lost = False    # ... and air data lost: no bars until FD off or an engage
        self.levels = None          # inner_loop.Levels picked at engage
        self.il_holder = None       # the inner loop that held the keys then
        self.stamps = {}            # law key -> (timestamp, when first seen)
        self.law_stale = None       # the law input too old for a command, logged once
        self.compare = Compare()
        self.response = None        # 7.2's attitude row, at attitude level
        self._reset_modes()
        self.engaging = None        # Pending engage
        self.leader = None
        self.last_send = None
        self.last_write = None
        self.published = None
        # A shaped roll sends the lateral target every cycle: 3 s of them.
        self.sent = {"lat": collections.deque(maxlen=32),
                     "vert": collections.deque(maxlen=8)}
        self.monitor_lost = False
        self.echo_flag = {}
        self.diseng_at = None
        self.orphan_said = False
        self.lat_watch = self.vert_watch = None
        self.arrest = None                  # APMON1: LVL's arrest, judged
        self.recovery = None
        self.overshoot = None
        self.envelope = None
        self.miscompare = Miscompare()
        self.active = {"lat": False, "vert": False, "compare": False, "miscompare": False,
                       "response": False}
        self.limit = False          # AP LIMIT: held until acknowledged
        self.hbeat = None
        self.status = {"mistracks": [], "lvl": [], "captures": [],
                       "miscompares": [], "limits": [], "nav": [], "speed": [],
                       "trim": [], "air": [], "clips": []}
        self._open()
        self.nav_keys = self.enabled and self._nav_keys_present()
        self.vor_keys = self.enabled and self._vor_keys_present()
        self.speed_keys = set(k for k in SPEED_KEYS if self.enabled and self._present(k))
        self.path_key = self.enabled and self._present(PATH_KEY)
        self.anorm_key = self.enabled and self._present(ANORM_KEY)
        self.along_key = self.enabled and self._present(ALONG_KEY)
        self.air_said = None        # the air-data check's reference, as last logged

    def _reset_modes(self):
        self.eng = False
        self.lat = self.vert = ""           # the modes commanded
        self.lat_shown = self.vert_shown = ""
        self.lat_pending = self.vert_pending = None
        self.lat_arm = ""                   # "GPS" or "VOR" while NAV is armed
        self.nav_trk = None                 # true deg last sent in GPS or VOR
        self.nav_heading = False            # ... a coded heading, sent as HDG (MISSHDG1)
        self.hdg_said = None                # ... the heading last said on APMSG
        self.cycle = 0                      # ... tick()'s cycle count, reset with the reads
        self.hdg_read = None                # ... (cycle, course) of this cycle's heading-leg read
        self.hdg_prev = None                # ... the last cycle's course, None off a heading leg
        self.nav_target = None              # ... the last NAV target, held over an unconfirmed read
        self.nav_src = None                 # Nav.src NAV was pressed on
        self.station = None                 # VOR: the station passage (station.py)
        self.flag_for = None                # the station flag clock last said
        self.trk_hold = None                # true deg; None while re-taking
        self.turn_dir = None
        self.last_bug = None
        self.hdg_sent = None                # magnetic deg last sent in HDG
        self.vs_zero_alt = None             # VS 0's fixed altitude
        self.roll_ref = None                # ROLLIN1: the roll command, deg
        self.roll_at = None
        self.shaped = False                 # the lateral target last sent was shaped
        self.capturing = False
        self.cap_target = None
        self.cap_rate = 0
        self.altref = None
        self.lvl_alt = False                # LVL past 0 fpm, holding altref
        self.lvl_from = None                # LVL's 0 fpm target: ALT at the press
        self.lvl_stop = None                # ... at attitude level: where its arrest stops
        self.ias_sel = None                 # ILOOP5: IASSEL as last set, kt
        self.ias_hold = None                # ... its law (speed.Hold)
        self.ias_fpm = None                 # ... the rate it wants this cycle
        self.ias_said = None                # ... the limit last said
        self.ias_held_vs = None             # ... VS while last on its speed, fpm
        self.ias_short = None               # ... (side, since, kt short) the cue's window
        self.ias_short_f = None             # ... (side, kt short, at) the shortfall, smoothed
        self.ias_cue = None                 # ... the power cue said, until it clears

    # ------------------------------------------------------------------
    # The bus
    # ------------------------------------------------------------------
    def _item(self, key):
        return self.parent.db_get_item(key)

    def _valid(self, key):
        """The value, or None when old, bad, failed or never written."""
        item = self._item(key)
        value, _ann, old, bad, fail, _sec = item.value
        if not item.written or old or bad or fail:
            return None
        return value

    def _trusted(self, key):
        """A monitored value, only from its second write since it was last
        invalid: a value written before its source's first real message is
        not the airplane (section 7.2, the first-message rule)."""
        item = self._item(key)
        value = self._valid(key)
        seen = self.trust.setdefault(key, [None, 0])
        if value is None:
            seen[:] = [None, 0]
            return None
        if item.timestamp != seen[0]:
            seen[0] = item.timestamp
            seen[1] += 1
        return value if seen[1] >= 2 else None

    def _target(self, key):
        """A pilot setting, None until written: tol 0 reads an unwritten
        key as a healthy 0 (Architecture, on fix-gateway#594)."""
        item = self._item(key)
        value, _ann, _old, bad, fail, _sec = item.value
        if not item.written or bad or fail:
            return None
        return value

    def _inputs(self):
        i = {k: self._trusted(k) for k in MONITORED}
        for k in ("HEAD", "TAS", "IAS", "MAGVAR"):
            i[k] = self._valid(k)
        for k in TARGET_KEYS:
            i[k] = self._target(k)
        i["ok"] = all(i[k] is not None for k in MONITORED)
        i["VPATH"] = self._valid("VPATH") if self.path_key else None
        i["GS"] = self._valid("GS") if self.path_key and "GS" in self.speed_keys else None
        return i

    def _present(self, key):
        try:
            self._item(key)
        except KeyError:
            return False
        return True

    def _nav_keys_present(self):
        missing = []
        for key in NAV_KEYS:
            try:
                self._item(key)
            except KeyError:
                missing.append(key)
        if missing:
            self.log.warning("guidance: NAV not offered: the database has no %s",
                             ", ".join(missing))
        return not missing

    def _vor_keys_present(self):
        missing = [k for k in VOR_KEYS if not self._present(k)]
        if missing and len(missing) < len(VOR_KEYS):
            self.log.warning("guidance: NAV on a VOR not offered: the database has no %s",
                             ", ".join(missing))
        return not missing

    def _radio(self):
        """The VOR radio on the HSI, 0 (NAV1) or 1 (NAV2), or None for the
        GPS: ``NAVSRC`` 2 or 3, or never written (its initial is GPS)."""
        if not self._present("NAVSRC"):
            return None
        src = self._target("NAVSRC")
        if src is None:
            return None
        src = int(round(src))
        return src if src in NAVSRC_RADIOS else None

    def _nav(self, inp):
        """NAV's guidance (section 4.5) from the source on the HSI, as
        ``(Nav, None)``, or ``(None, why)`` when there is none to fly."""
        radio = self._radio()
        if radio is not None:
            return self._vor(inp, radio)
        return self._gps(inp)

    def _vor(self, inp, radio):
        """VORNAV1: the NAVSRC select's outputs, for the radio on the HSI.
        A localizer or a radio with no VOR tuned is refused; a supplemental
        receiver is not (Bill, AER-6245: no adapter refuses coupling on
        ``NAVSUPP`` 1), it is said on APMSG at the press; a flagged signal is returned with ``flag`` set, for the
        station passage to judge. Each key by name, for the register's scan."""
        name = "NAV{}".format(radio + 1)
        if not self.vor_keys:
            return None, "no VOR guidance on this installation"
        kind = self._valid("NAVTYPE")
        if kind in (NAV_LOC, NAV_BC):
            # Coupled approaches are CAP-503's: never the GPS plan instead.
            return None, "{} is a localizer, no approach mode".format(name)
        if kind != NAV_VOR:
            return None, "no VOR on {}".format(name)
        if inp["MAGVAR"] is None:
            return None, "no magnetic variation"
        crs = self._valid("COURSE")
        if crs is None:
            return None, "no {} course".format(name)
        freq = self._freq(radio)
        src = ("VOR", radio, round(freq, 2) if freq else None)
        cdi, valid, tf = self._valid("CDI"), self._valid("CDIV"), self._valid("TOFROM")
        flag = None
        if cdi is None or valid != 1 or tf not in (TF_TO, TF_FROM):
            flag = "no {} signal".format(name)
        dev = None if cdi is None else laws.vor_deviation(cdi)
        return Nav("VOR", laws.mag_to_true(crs, inp["MAGVAR"]), dev, None, src,
                   None if tf is None else int(round(tf)), flag), None

    def _supplemental(self):
        """The receiver on the HSI says it is supplemental (``NAVSUPP`` 1,
        the SDR VOR). Optional: a database without the key has none."""
        return self._present("NAVSUPP") and self._valid("NAVSUPP") == 1

    def _freq(self, radio):
        """The radio's active frequency, MHz, or None when not reported.
        Each key by name, for the register's scan."""
        if radio == 0:
            return self._valid("NAV1FREQ") if self._present("NAV1FREQ") else None
        return self._valid("NAV2FREQ") if self._present("NAV2FREQ") else None

    def _gps(self, inp):
        """The GPSSRC select's outputs and the engine's state. Each key by
        name, for the register's scan."""
        if not self.nav_keys:
            return None, "no navigator"
        if self._target("GPSSRC") == 1:
            # D4: what NAV means under an external navigator is Bill's.
            return None, "external navigator"
        # GOMISS3: the MAP's suspend is flown, FROM the MAP on the final
        # course's extension, and NAV stays on through Fly the missed.
        # FPLSUSPMAP is read before and after the rest: the engine writes it
        # first as it rises and last as it falls, so a cycle read across
        # either change sees it set (_map_suspend).
        # MISSHDG1: FPLPHASE HEADING likewise, read before and after: the
        # engine writes FPLTURN before it rises, and lets it fall only after
        # the next course and cross-track (Architecture, AER-9639).
        at_map = self._map_suspend()
        heading = self._valid("FPLPHASE") == PHASE_HEADING
        state = self._valid("FPLSTATE")
        crs, xtk = self._valid("GPSCRS"), self._valid("XTRACK")
        tf = self._valid("GPSTF")
        at_map = self._map_suspend() or at_map
        heading = self._valid("FPLPHASE") == PHASE_HEADING or heading
        if state == FPL_SUSP and not at_map:
            return None, "VECTORS" if self._valid("FPLPHASE") == "VECTORS" else "SUSP"
        if state == FPL_OBS:
            return None, "OBS"
        if state == 0:
            return None, "no active leg"
        if state == FPL_LEG and heading:
            return self._heading_leg(inp, crs)
        self._heading_read(None)
        flown = (FPL_LEG, FPL_DIRECT, FPL_SUSP) if at_map else (FPL_LEG, FPL_DIRECT)
        if state not in flown or crs is None or xtk is None:
            return None, "GPS fix lost" if self._fix_lost() else "no GPS guidance"
        if tf == TF_FROM and not at_map:
            return None, "past the last waypoint"
        if inp["MAGVAR"] is None:
            return None, "no magnetic variation"
        gs = self._valid("GS")
        if gs is None:
            gs = inp["TAS"]
        return gps_nav(laws.mag_to_true(crs, inp["MAGVAR"]), float(xtk), gs), None

    def _heading_leg(self, inp, crs):
        """MISSHDG1: the engine's active leg is a heading the procedure codes
        (``FPLPHASE`` HEADING), ``GPSCRS`` that heading, magnetic, and
        ``FPLTURN`` its coded turn while that is owed. There is no path, so
        ``XTRACK`` is not read. The engine ends the leg where the heading
        meets the next course, and the course is flown from there."""
        if crs is None:
            return None, "GPS fix lost" if self._fix_lost() else "no GPS guidance"
        if inp["MAGVAR"] is None:
            return None, "no magnetic variation"
        # Required: without it the coded turn would be flown the short way.
        said = self._valid("FPLTURN") if self._present("FPLTURN") else None
        if said not in ("", "L", "R"):
            return None, "no coded turn"
        gs = self._valid("GS")
        if gs is None:
            gs = inp["TAS"]
        turn = TURNS.get(said)
        return Nav("GPS", laws.mag_to_true(crs, inp["MAGVAR"]), None, gs, ("GPS", None, None),
                   None, None, True, turn, self._heading_read(crs)), None

    def _heading_read(self, crs):
        """Note this cycle's heading-leg course (None: no heading leg), and
        say whether the last cycle read the same one, to within
        HDG_CONFIRM_DEG. A read across an edge of the leg can pair HEADING
        with the climb's course on the way in, or the next course on the way
        out; neither is read twice running (Architecture, #908)."""
        # Keyed on the 10 Hz cycle, never the clock: the plugin's clock is
        # time.monotonic, which moves between the reads one cycle makes
        # (Architecture, #908).
        if self.hdg_read is not None and self.hdg_read[0] != self.cycle:
            self.hdg_prev = self.hdg_read[1]
        self.hdg_read = (self.cycle, crs)
        return (crs is not None and self.hdg_prev is not None
                and abs(laws.wrap180(crs - self.hdg_prev)) <= HDG_CONFIRM_DEG)

    def _map_suspend(self):
        """The plan is suspended at the MAP, the suspend Fly the missed
        ends (``FPLSUSPMAP`` 1), not the pilot's SUSP or vectors. Optional:
        a database without the key, or the key old, reads as a SUSP."""
        return self._present("FPLSUSPMAP") and self._valid("FPLSUSPMAP") == 1

    def _nav_captures(self, nav, inp):
        if nav.mode == "VOR":
            return laws.vor_captures(-nav.xtk / laws.VOR_FULL_SCALE_DEG, inp["TRACK"],
                                     nav.dtk, self.vor_gain)
        return laws.nav_captures(nav.xtk, inp["TRACK"], nav.dtk, nav.gs, self.nav_lookahead)

    def _nav_track(self, nav, now):
        """The track NAV sends this cycle, true deg."""
        if nav.mode == "VOR":
            st = self.station
            if st is None or st.holding or nav.xtk is None:
                return nav.dtk % 360.0
            return laws.vor_track(nav.dtk, nav.xtk, st.gain(self.vor_gain, now))
        return laws.nav_track(nav.dtk, nav.xtk, nav.gs, self.nav_lookahead)

    def _source_changed(self, nav):
        """Why NAV may not go on with ``nav``: another source than the one
        NAV was pressed on, or its radio retuned. None when it may."""
        was = self.nav_src
        if was is None or nav.src == was:
            return None
        if was[:2] == nav.src[:2]:
            if was[2] is None or nav.src[2] is None:
                return None     # a frequency not reported is no retune
            return "NAV{} retuned".format(nav.src[1] + 1)
        return "nav source changed"

    def _fix_lost(self):
        """The receiver's fix type, written and now old, failed or below 3-D:
        the engine fails its guidance for that (AER-4217). Only the words of
        a refusal or a loss; never written, no source reports one."""
        item = self._item("GPS_FIX_TYPE")
        value, _ann, old, _bad, fail, _sec = item.value
        return item.written and (old or fail or value < 3)

    def _inner(self):
        """What the inner loop reports, or None for a key gone old. Each
        key by name: the writer register's scan sees a read only so."""
        v = self._valid
        t = self._trusted
        return {"ILENG": v("ILENG"), "ILLAT": v("ILLAT"), "ILVERT": v("ILVERT"),
                "ILROLL": v("ILROLL"), "ILPITCH": v("ILPITCH"),
                "ILCAPS": v("ILCAPS"), "ILMSG": v("ILMSG"),
                "ILAROLL": t("ILAROLL"), "ILAPITCH": t("ILAPITCH"),
                "ILDATUM": v("ILDATUM"), "ILPEFF": t("ILPEFF"),
                "ILMON": self._optional_valid("ILMON")}

    def _optional_valid(self, key):
        """``_valid``, and None where the database has no such key: one
        loaded from before the key existed declares nothing."""
        try:
            return self._valid(key)
        except KeyError:
            return None

    def _send(self, what):
        line = self._read("ILCMD")
        try:
            seq = int(str(line).split()[0])
        except (IndexError, ValueError):
            seq = 0
        seq = seq + 1 if seq < 2147483647 else 1
        self.parent.db_write("ILCMD", request_line(seq, what))
        if what == inner_loop.DISENGAGE:
            self.diseng_at = self.clock()
        if isinstance(what, Target):
            self.sent["lat" if what.lateral else "vert"].append((self.clock(), what))

    # ------------------------------------------------------------------
    # The 10 Hz cycle
    # ------------------------------------------------------------------
    def tick(self):
        if not self.enabled:
            return
        self.cycle += 1                     # one per 10 Hz cycle (_heading_read)
        now = self.clock()
        leader = bool(self.parent.quorum.leader)
        if not leader:
            if self.leader:
                self.log.info("guidance: no longer the quorum leader: silent")
                self._reset_modes()
                self.engaging = None
                self.levels = self.il_holder = None
                self.fd = False
                self.fd_air, self.fd_air_lost = None, False
            self.leader = False
            for _ in self._drain():
                pass
            return
        handover = self.leader is False
        self.leader = True
        inp = self._inputs()
        self._limit_selection(inp, now)
        inp["NAVFLOOR"] = self._nav_floor(inp, now)
        self._speed(inp, now)
        il = self._inner()
        self._watch_inner(il, inp, now, handover)
        for request in self._drain():
            self._command(request, inp, il, now)
        if self.eng and self._flies_pitch():
            self._watch_air_data(inp, now)
        if self.fd and not (self.eng or self.engaging):
            self._watch_fd_air_data(inp, now)
        else:
            self.fd_air = None
        if self.eng or self.engaging or self.fd:
            self._laws(inp, now)
            self._roll(inp, now)
        if self.eng or self.engaging:
            self._verify(il, now)
            # A speed bound that starts or ends goes out this cycle, not at
            # the next 2 Hz send: half a second is 2 kt at 4 kt/s (FGCSPD).
            self._vertical(inp)
            if (self.last_send is None or now - self.last_send >= SEND_S
                    or self.spd_hold != self.spd_sent):
                self._send_targets(inp, now)
            else:
                # ROLLIN1: a shaped roll moves every cycle, so its target
                # goes out every cycle, from the first to the one ending it.
                self._send_lateral(inp, now, shaped_only=True)
        self.fd_cmd = self._fd_law(inp) if (self.eng or self.engaging or self.fd) else None
        if self.fd_air_lost and not (self.eng or self.engaging):
            self.fd_cmd = None      # FDAIR1: no bars, and nothing wound on the frozen VS
        if self.fd_cmd is None:
            self.vlaw = None        # the law starts again on the airplane
        if self.eng or self.engaging:
            self._send_attitude(inp, now)
        if self.eng:
            self._monitor(inp, il, now)
        self._watch_trim(inp, il, now)
        self._bars(il)
        self._speed_say(now)
        self._publish(inp, il, now)
        self._heartbeat()

    def _drain(self):
        while not self.requests.empty():
            yield self.requests.get_nowait()

    # ------------------------------------------------------------------
    # The inner loop's own news
    # ------------------------------------------------------------------
    def _watch_inner(self, il, inp, now, handover):
        ileng = il["ILENG"]
        if self.eng and ileng is None:
            self._auto_disconnect("Inner loop lost", now, send=True)
            return
        if self.eng and ileng is False:
            self._auto_disconnect(il["ILMSG"] or "Inner loop disengaged", now)
            return
        if self.engaging is not None and il["ILCAPS"]:
            # Picked at engage, and fixed once engaged (3.6.3).
            self._pick_levels(il)
        elif self.eng and self._inner_changed(il):
            self._auto_disconnect("Inner loop changed", now, send=True)
            return
        if not ileng or self.eng or self.engaging:
            self.orphan_said = False
            return
        # Engaged, and not by this computer: a restart, a new quorum leader,
        # or a DISENG not yet seen. After our own DISENG, wait for it.
        if self.diseng_at is not None and now - self.diseng_at < DISENG_GRACE_S:
            return
        why = ("Lane change" if handover
               else "Inner loop engaged without the guidance computer")
        self._send(inner_loop.DISENGAGE)
        if not self.orphan_said:
            self.orphan_said = True
            self.log.warning("guidance: %s: disengaging the inner loop", why)
            self._disengaged(now)
            self._say(why, now)

    def _auto_disconnect(self, why, now, send=False):
        self.log.warning("guidance: autopilot disconnected: %s", why)
        if send:
            self._send(inner_loop.DISENGAGE)
        self._stop()
        self._disengaged(now)
        self._say(why, now)

    def _pilot_disc(self, now):
        self._send(inner_loop.DISENGAGE)
        self._pilot_disconnect(now)
        self._stop()
        self._disengaged(now)

    def _pick_levels(self, il):
        levels = inner_loop.levels(il["ILCAPS"])
        if levels != self.levels:
            self.log.info("guidance: inner loop levels: %s", levels)
        self.levels = levels
        self.il_holder = holder_of(inner_loop.INNER_LOOP_KEYS)

    def _inner_changed(self, il):
        """Another inner loop holds the keys, or the one engaged offers
        another level on an axis than at engage (3.6.3). An ``ILCAPS`` gone
        old or empty is not a change: the inner loop's loss is said by
        ``ILENG``."""
        if self.levels is None:
            return False
        if holder_of(inner_loop.INNER_LOOP_KEYS) is not self.il_holder:
            self.log.warning("guidance: another inner loop holds the inner-loop keys")
            return True
        if il["ILCAPS"] and inner_loop.levels(il["ILCAPS"]) != self.levels:
            self.log.warning("guidance: the inner loop now offers %s, not %s",
                             inner_loop.levels(il["ILCAPS"]), self.levels)
            return True
        return False

    def _flies_pitch(self):
        """Engaged or engaging on an inner loop that flies our pitch."""
        return (bool(self.eng or self.engaging) and self.levels is not None
                and self.levels.pitch == ATTITUDE)

    def _stop(self):
        self.engaging = None
        self.levels = self.il_holder = None
        self.lat_watch = self.vert_watch = None
        self.arrest = None                  # APMON1: LVL's arrest, judged
        self.recovery = None
        self.envelope = None
        self.miscompare = Miscompare()
        self.response = None
        # FDAIR1: the flight director left on goes on with the check, its
        # history and all, not afresh at a disconnect, which a transient
        # often brings.
        self.fd_air = self.air if self.fd else None
        self.air = None
        self.att_sent.clear()
        self.clip_seen.clear()
        self.clip, self.first_cmd_at = 0.0, None
        self.monitor_lost = False
        self.echo_flag = {}
        self.active = dict.fromkeys(self.active, False)
        if self.fd:
            # The flight director stays on in the modes it had (section 5),
            # now taken by our own laws: a mode the inner loop had not yet
            # taken is the flight director's at once.
            self.eng = False
            self.lat_pending = self.vert_pending = None
            self.lat_shown, self.vert_shown = self.lat, self.vert
        else:
            self._reset_modes()

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------
    def _caps(self, il):
        """Section 6: what is built, what the inner loop can fly, and what
        the installation feeds. DISC always: it acknowledges the alert a lost
        inner loop raises."""
        caps = {"DISC"}
        offer = il["ILCAPS"]
        if offer is not None and il["ILENG"] is not None:
            can = set(str(offer).split(","))
            if {"TRK", "ALT", "VS"} <= can:
                caps |= {"AP", "FD", "LVL", "VS", "ALT"}
                if "HDG" in can:
                    caps.add("HDG")
                if "TRK" in can and (self.nav_keys or self.vor_keys):
                    caps.add("NAV")
                if self._ias_offered(can):
                    caps.add("IAS")
        return tuple(r for r in REQUESTS if r in BUILT and r in caps)

    def _ias_offered(self, can):
        """ILOOP5: IAS is our own law, so only over an inner loop that flies
        our pitch (``PATT``) and holds an ``IAS`` target as its bound, and
        only where the speed protection can stand behind it: a minimum speed
        and a second source of airspeed in the database (section 9.7). A
        provider that flies its own speed law to an ``IAS`` target is not
        offered it: nothing here would cross-check its pitot."""
        return ("IAS" in can and inner_loop.PITCH_ATT in can
                and self._stall_speed()[0] is not None
                and bool(self.speed_keys & {"GS", "AOA"}))

    def _command(self, request, inp, il, now):
        if isinstance(request, Notice):
            self._say(request.text, now)
            return
        if request not in REQUESTS:
            self._say("Unknown request {}".format(request or '""'), now)
            return
        if request not in self._caps(il) and not (request == "FD" and self.fd):
            # FD off is never refused: the bars go with it.
            self._say("{} is not available on this autopilot".format(request), now)
            return
        on = self.eng or self.engaging
        if request == "FD":
            if on:
                self._say("FD stays on while AP is engaged", now)
            elif self.fd:
                self._fd_off()
            else:
                self._fd_on(inp, now)
            return
        if request == "DISC":
            if on:
                self._pilot_disc(now)
            else:
                self._acknowledge("acknowledged")
            return
        if request == "AP":
            if on:
                self._pilot_disc(now)
            else:
                self._engage(False, inp, il, now)
            return
        if request == "LVL":
            if not on:
                if self.lvl_engages:
                    self._engage(True, inp, il, now)
                else:
                    self._say("LVL refused: engage AP first", now)
            elif self.lat != "LVL" or self.vert != "LVL":
                if self._refused_inputs("LVL", inp, now):
                    return
                self._set_lat("LVL", inp, now)
                self._set_vert("LVL", inp, now)
            return
        if not (self.eng or self.fd):
            self._say("{} refused: engage AP or FD first".format(request), now)
            return
        if self._refused_inputs(request, inp, now, inner=bool(on)):
            return
        if request == "HDG":
            if self.lat == "HDG":
                self._set_lat("ROL", inp, now)
            elif inp["HEADBUG"] is None:
                self._say("HDG refused: no heading bug", now)
            elif inp["MAGVAR"] is None:
                self._say("HDG refused: no magnetic variation", now)
            else:
                self._set_lat("HDG", inp, now)
        elif request == "NAV":
            self._nav_request(inp, now)
        elif self.capturing and request != "ALT":
            self._say("{} refused: capturing ALT SEL".format(request), now)
        elif request == "VS":
            if self.vert == "VS":
                self._engage_vertical(inp, now)
            elif not inp["VSSEL"]:
                self._say("VS refused: no vertical speed set", now)
            else:
                self._set_vert("VS", inp, now)
        elif request == "ALT":
            if self.vert == "ALT" and not self.capturing:
                self._engage_vertical(inp, now)
            else:
                self._set_vert("ALT", inp, now)
        elif request == "IAS":
            if self.vert == "IAS":
                self._engage_vertical(inp, now)
            elif not inp["IASSEL"]:
                self._say("IAS refused: no airspeed set", now)
            else:
                why = speed.cannot_hold(self.spd)
                if why:
                    self._say("IAS refused: {}".format(why), now)
                else:
                    self._set_vert("IAS", inp, now)

    def _nav_request(self, inp, now):
        """Section 4.5: a press of NAV. Active, it cancels to ROL; armed, it
        disarms. Otherwise it engages at once where an armed NAV would
        capture (near the path), and arms elsewhere, on the source the HSI
        shows: GPS, or VOR (VORNAV1)."""
        if self.lat in NAV_MODES:
            self._set_lat("ROL", inp, now)
            return
        if self.lat_arm:
            self.lat_arm = ""
            self.log.info("guidance: NAV disarmed")
            return
        nav, why = self._nav(inp)
        if nav is not None and nav.flag:
            nav, why = None, nav.flag
        if nav is None:
            self._say("NAV refused: {}".format(why), now)
            return
        self.nav_src = nav.src
        if nav.mode == "VOR" and self._supplemental():
            # Until SDRVOR4's caution exists, the press says so (AER-9200).
            self._say("NAV{} is supplemental: not a certified receiver".format(
                nav.src[1] + 1), now)
        if nav.heading or self._nav_captures(nav, inp):
            # A heading leg has no path to arm on: NAV flies it at once.
            self._set_lat(nav.mode, inp, now)
        else:
            self.lat_arm = nav.mode
            self.log.info("guidance: NAV armed, %.2f %s from the %s", nav.xtk,
                          "deg" if nav.mode == "VOR" else "nm",
                          "course" if nav.mode == "VOR" else "path")

    def _independence(self):
        """The inner loop's own plugin among the monitored keys' writers:
        the monitor would compare the inner loop with itself (section 7.2,
        review F1). Returns the first such key, or None.

        Waived per key for an inner loop that declares itself a simulator
        (ATTX1; section 9.11, accepted by Bill 2026-12-26): a key written by
        that simulator's plugin alone is the simulator's own sensor, since
        the airplane, its servos and those sensors are one program. A key
        another plugin writes as well is checked as for any inner loop. The
        writers are the database's, at run time; which plugins may declare
        themselves a simulator is a CI check on the register
        (``tests/arch/test_simulator_exemption.py``). The log and the status
        say so, once an engage: on it the monitors compare the simulator
        with itself."""
        own = set(self._item("ILENG").writers)
        if not own:
            return None
        sim = self._sim_inner()
        for key in MONITORED:
            writers = set(self._item(key).writers)
            if not own & writers:
                continue
            if sim and writers <= own:
                continue        # the simulator's own sensor, this key alone (9.11)
            return key
        return None

    def _hold_to_tier(self, il, now):
        """ILMON1 (section 9.13): at an engage, what the inner loop declares
        held against the tier, at the levels picked. Engaged either way; what
        is short is said once, on APMSG, and logged with what is only
        recommended. Nothing here refuses: section 7.2's refusal is apart."""
        words = inner_loop.declared(il["ILMON"])
        self.mon_status = tiers.status(self.tier, words, self.levels)
        self.log.info("guidance: monitoring tier %s", self.mon_status)
        text = tiers.message(self.tier, words, self.levels)
        if text:
            self.log.warning("guidance: %s", text)
            self._say(text, now)

    def _contract_refusal(self, il):
        """ILMON1 (section 9.13; Bill, 2026-12-28, on AER-9300): why an
        ``AP`` or ``LVL`` is refused, in the pilot's words, said after "AP
        refused: " (AER-9326), or "". On an axis flown at
        attitude level a provider must declare 9.11's bounds and limits
        (``BOUNDS``, ``LIMITS``), and its own attitude (``OWNATT``): with
        neither, nothing stands between a wrong law, or a display AHRS that
        fails reading valid, and the surface (AC 23.1311-1C para 8.3.2 for
        the second, which extends 7.2's refusal). Every tier, the Sim tier
        included: the exemption is the provider's ``SIMULATOR`` (9.11), never
        the config's tier or the bus word ``SIM``. No fallback to target
        level: the attitude-level providers hold their targets as bounds and
        do not fly them."""
        if self.levels is None or not self.levels.attitude or self._sim_inner():
            return ""
        words = inner_loop.declared(il["ILMON"])
        lacks = [name for word, name in ((inner_loop.BOUNDS, "bounds"),
                                         (inner_loop.LIMITS, "limits")) if word not in words]
        if lacks:
            self.log.warning("guidance: the inner loop declares no %s", " or ".join(lacks))
            return tiers.NO_LIMITS
        if inner_loop.OWN_ATT not in words:
            return tiers.NO_ATTITUDE
        return ""

    def _sim_inner(self):
        """The inner loop that holds the inner-loop keys in this process
        says it is a simulator's (``SIMULATOR = True`` on it)."""
        return bool(getattr(holder_of(inner_loop.INNER_LOOP_KEYS), "SIMULATOR", False))

    def _lag(self):
        """(lag, whose): the capture's lag behind a moving altitude target,
        s. The config's when it states one; else the inner loop's own, which
        it measured on its airplane (``CAPTURE_LAG_S`` on the holder of the
        inner-loop keys); else AFC8b's under ArduPlane."""
        if self.capture_lag is not None:
            return self.capture_lag, "the config's"
        lag = getattr(holder_of(inner_loop.INNER_LOOP_KEYS), "CAPTURE_LAG_S", None)
        if lag:
            return float(lag), "the inner loop's"
        return CAPTURE_LAG_S, "the default"

    @property
    def tau(self):
        return laws.capture_tau(self._lag()[0])

    def _bank_over(self):
        """The fraction of a commanded bank the inner loop flies past it
        (``BANK_OVERSHOOT`` on the holder of the inner-loop keys; 0 when it
        says none)."""
        return max(0.0, float(getattr(holder_of(inner_loop.INNER_LOOP_KEYS),
                                      "BANK_OVERSHOOT", 0.0) or 0.0))

    def _refused_inputs(self, request, inp, now, inner=True):
        """``inner`` False for the flight director alone: no inner loop is
        asked, so there is nothing for the monitor to be independent of."""
        if not inp["ok"]:
            lost = [k for k in MONITORED if inp[k] is None]
            self._say("No attitude: {} not available ({})".format(
                request, ",".join(lost)), now)
            return True
        if not inner:
            return False
        key = self._independence()
        if key is not None:
            self._say("Monitor not independent: {} from the inner loop".format(key), now)
            return True
        return False

    def _engage(self, lvl, inp, il, now):
        request = "LVL" if lvl else "AP"
        if self._refused_inputs(request, inp, now):
            return
        if il["ILENG"] is None:
            self._say("{} refused: no inner loop".format(request), now)
            return
        if not lvl and (abs(inp["ROLL"]) > ENGAGE_BANK_DEG
                        or abs(inp["PITCH"]) > ENGAGE_PITCH_DEG):
            self._say("Out of limits: use LVL", now)
            return
        self.levels = None
        self._pick_levels(il)
        why = self._contract_refusal(il)
        if why:
            self.levels = None
            self.log.warning("guidance: %s refused: %s", request, why)
            self._say("{} refused: {}".format(request, why), now)
            return
        self._acknowledge("cleared by a new engage")
        if self._sim_inner():
            self.log.info("guidance: a simulator's inner loop: the monitors compare "
                          "the simulator with itself")
        self.log.info("guidance: capture lag %.1f s (%s); bank flown past the command %.0f%%",
                      self._lag()[0], self._lag()[1], 100.0 * self._bank_over())
        if self.fd and not lvl:
            # Para 27a(6): into the flight director's active modes and
            # targets, the capture included; VSSEL is left as it is.
            self.lat_pending = self.vert_pending = None
            self.engaging = Pending(request, now, self.take_s, None)
            self.log.info("guidance: AP: engaging into the FD's %s, %s",
                          self.lat, self.vert)
            self._send(inner_loop.ENGAGE)
            self._send_targets(inp, now)
            return
        self._reset_modes()
        self.engaging = Pending(request, now, self.take_s, None)
        self.lat = self.lat_shown = "LVL" if lvl else "ROL"
        if lvl:
            self.vert = self.vert_shown = "LVL"
            self._lvl_press(inp)
            self.recovery = True        # measured from when LVL is taken
        else:
            self._engage_vertical(inp, now, shown=True)
        self.log.info("guidance: %s: engaging", request)
        self._send(inner_loop.ENGAGE)
        self._send_targets(inp, now)

    def _fd_on(self, inp, now):
        """The flight director alone, in ROL and VS at the current rate, as
        AP engages (D2): the modes AC 25.1329-1C para 28a(1)(e) finds
        acceptable at a flight director's engagement."""
        if self._refused_inputs("FD", inp, now, inner=False):
            return
        self._reset_modes()
        self.fd = True
        self.fd_air, self.fd_air_lost = None, False
        self.lat = self.lat_shown = "ROL"
        self._engage_vertical(inp, now, shown=True)
        self.log.info("guidance: FD on")

    def _fd_off(self):
        self.fd = False
        self.fd_air, self.fd_air_lost = None, False
        self._reset_modes()
        self.recovery = self.overshoot = None
        self.log.info("guidance: FD off")

    # ------------------------------------------------------------------
    # Modes
    # ------------------------------------------------------------------
    def _snapshot(self, axis):
        mode = self.lat if axis == "lat" else self.vert
        return Snapshot(mode, self.trk_hold, self.turn_dir, self.vs_zero_alt)

    def _set_lat(self, mode, inp, now, before=None):
        if before is None:
            before = self._snapshot("lat")
        self.lat, self.trk_hold, self.turn_dir = mode, None, None
        self.nav_target = None
        if mode in NAV_MODES + ("LVL",):
            self.lat_arm = ""
        self.station = Station(cone_s=self.vor_cone_s) if mode == "VOR" else None
        if mode == "HDG":
            self.last_bug = inp["HEADBUG"]
            self.hdg_sent = None
        if mode == "LVL":
            self.recovery = True        # measured from when LVL is taken
            self.envelope = None        # a recovery: the trend test (4.6)
        if not (self.eng or self.engaging):
            self.lat_shown = mode       # the flight director alone takes it
            return
        self.lat_pending = Pending(mode, now, self.take_s, before)
        self._send_lateral(inp, now)

    def _set_vert(self, mode, inp, now):
        before = self._snapshot("vert")
        if self.capturing:
            self.capturing = False
            self.cap_target = None
        self.vert, self.lvl_alt = mode, False
        if mode == "LVL":
            self._lvl_press(inp)
        if mode == "VS":
            self.vs_zero_alt = None
        elif mode == "ALT":
            self.altref = laws.round_to(inp["ALT"], laws.ALT_ROUND_FT)
        elif mode == "IAS":
            self.ias_sel, self.ias_hold, self.ias_said = inp["IASSEL"], speed.Hold(), None
            self.ias_held_vs = None
            self.ias_short = self.ias_cue = self.ias_short_f = None
            self._ias_law(inp, now)
        if not (self.eng or self.engaging):
            self.vert_shown = mode
            return
        self.vert_pending = Pending(mode, now, self.take_s, before)
        self._send_vertical(inp, now)

    def _vs_limited(self, rate):
        """``rate`` held inside the vertical-speed limits (VSLIM1)."""
        down, up = self.vs_limits
        return max(down, min(up, rate))

    def _say_limited(self, rate, now):
        self._say("VS limited to {:,d} fpm {}".format(abs(int(rate)), "up" if rate > 0 else "down"),
                  now)

    def _limit_selection(self, inp, now):
        """VSLIM1: a ``VSSEL`` outside the limits, whoever set it, is written
        back at the limit and said, so an extreme entry is never carried
        (Bill, 2026-12-28) and the box shows the rate flown."""
        sel = inp["VSSEL"]
        if sel is None:
            return
        held = self._vs_limited(int(sel))
        if held != sel:
            self.log.warning("guidance: VSSEL %d is outside the limits: %d", sel, held)
            self.parent.db_write("VSSEL", held)
            inp["VSSEL"] = held
            self._say_limited(held, now)

    def _engage_vertical(self, inp, now, shown=False, fpm=None):
        """D2: VS at the current rate to 100 fpm, synced to VSSEL, and no
        more than the limits (VSLIM1). ``fpm``: at that rate instead."""
        rate = laws.round_to(inp["VS"] if fpm is None else fpm, laws.VS_ROUND_FPM)
        held = self._vs_limited(rate)
        if held != rate:
            rate = held
            self._say_limited(rate, now)
        if inp["VSSEL"] != rate:
            # The guidance computer writes a pilot setting here, as the
            # X-Plane source does: an echo cell in the register.
            self.parent.db_write("VSSEL", rate)
            inp["VSSEL"] = rate
        if shown:
            self.vert = self.vert_shown = "VS"
            self.vs_zero_alt = None
            self.capturing, self.cap_target = False, None
        else:
            self._set_vert("VS", inp, now)

    def _lvl_press(self, inp):
        """LVL's 0 fpm limit, taken once at the press: the altitude then,
        and, for an inner loop at attitude level, the altitude where our own
        arrest stops the climb or descent (``laws.arrest_ft``)."""
        self.lvl_from = laws.round_to(inp["ALT"], 1)
        self.lvl_stop = laws.round_to(inp["ALT"] + laws.arrest_ft(inp["VS"], self._lag()[0]), 1)

    def _vs_target(self, inp):
        """(rate, limit, armed) for VS: ``VSSEL``, toward ``ALTSEL`` when it
        lies ahead, else toward the end of the range. A rate of 0 holds the
        altitude it started at."""
        rate = int(inp["VSSEL"] or 0)
        alt = inp["ALT"]
        if rate == 0:
            if self.vs_zero_alt is None:
                self.vs_zero_alt = laws.round_to(alt, laws.ALT_ROUND_FT)
            return 0, self.vs_zero_alt, False
        self.vs_zero_alt = None
        sel = inp["ALTSEL"]
        if sel is not None and (sel - alt) * rate > 0:
            return rate, int(sel), True
        lo, hi = inner_loop.ALT_RANGE
        return rate, hi if rate > 0 else lo, False

    def _laws(self, inp, now):
        """The phases that move without a request: ROL and LVL rolling out,
        LVL's 0 fpm, the capture."""
        if not inp["ok"]:
            return
        if self.lat in NAV_MODES or self.lat_arm:
            self._nav_laws(inp, now)
        if self.lat in ("ROL", "LVL") and self.trk_hold is None \
                and abs(inp["ROLL"]) < 3.0:
            self.trk_hold = inp["TRACK"]
        if self.vert == "LVL" and not self.lvl_alt and abs(inp["VS"]) < LEVEL_VS_FPM:
            self.lvl_alt = True
            self.altref = laws.round_to(inp["ALT"], laws.ALT_ROUND_FT)
        if self.recovery is True and self.eng and self.lat_shown == "LVL":
            self.recovery = Recovery(inp["ROLL"], inp["PITCH"], now)
        if self.recovery not in (None, True):
            text = self.recovery.update(inp["ROLL"], inp["PITCH"], now)
            if text:
                self.log.info("guidance: %s", text)
                self.status["lvl"].append(text)
                self.recovery = None
        if self.vert == "IAS" and not self.capturing:
            why = speed.cannot_hold(self.spd)
            if why:
                # Never IAS on an airspeed the protection cannot confirm. VS
                # flies the path, at the rate IAS last flew on its speed: at
                # the same power that rate holds the speed, where the rate
                # now is what the law asked of a pitot already going wrong
                # (a blocked pitot climbing read 13 kt high in the 8 s the
                # miscompare takes, and the rate had grown by 250 fpm). But
                # never more climb or descent than the airplane has now: a
                # held rate of the other sign, or larger, is a stale one, and
                # +1,200 held from before a power cut stalled the airplane at
                # idle with the protection off (Safety and Compliance, C1).
                text = "IAS lost: {}".format(why)
                self.log.warning("guidance: %s", text)
                self.status["speed"].append(text)
                self._say(text, now)
                if self.spd.state == speed.MISCOMPARE:
                    # The mode's loss is what the pilot reads; CAS's AP SPD
                    # MISCOMPARE (APSPD) says the rest, so the protection's
                    # own line does not cover it this cycle.
                    self.spd_said = "Speed protection off: {}".format(self.spd.why)
                self._engage_vertical(inp, now, fpm=self._fallback_rate(inp))
            else:
                self._ias_law(inp, now)
        if self.vert in ("VS", "IAS") and self.vert_shown == self.vert and self.vert_pending is None:
            self._capture(inp, now)
        self._watch_overshoot(inp, now)

    def _fallback_rate(self, inp):
        """ILOOP5: the rate VS takes at IAS lost, fpm: the rate IAS last held
        its speed at, when it has the sign of the rate now and is no larger;
        else the rate now (None: ``_engage_vertical``'s own)."""
        held, vs = self.ias_held_vs, inp["VS"]
        if held is None or vs is None or held * vs <= 0 or abs(held) > abs(vs):
            return None
        return held

    def _ias_armed(self, inp):
        """ILOOP5: in IAS, ``ALT`` is armed toward ``ALTSEL`` when it is set
        and the airplane is not already at it (section 4.1's IAS row)."""
        sel = inp["ALTSEL"]
        return sel is not None and abs(sel - inp["ALT"]) > CAPTURE_DONE_FT

    def _ias_target(self, inp, now=None):
        """ILOOP5: the speed IAS flies, kt: ``IASSEL`` held inside the speed
        protection's limits and their cautions (``speed.ias_limits``; 9.7),
        to the knot. A selection outside them is flown at the limit and said
        once, "IAS limited to 83 kt", never written back: the minimum moves
        with the bank."""
        sel = inp["IASSEL"]
        if sel:
            self.ias_sel = sel
        lo, hi = speed.ias_limits(self.spd)
        kt = self.ias_sel
        side = None
        if lo is not None and kt < lo:
            kt, side = lo, "min"
        elif hi is not None and kt > hi:
            kt, side = hi, "max"
        kt = int(math.ceil(kt) if side == "min" else math.floor(kt) if side == "max" else round(kt))
        if now is not None and side != self.ias_said:
            self.ias_said = side
            if side:
                text = "IAS limited to {:d} kt".format(kt)
                self.log.warning("guidance: IASSEL %g kt outside the speed limits: %s", sel, text)
                self._say(text, now)
        return kt

    def _ias_law(self, inp, now):
        """ILOOP5: the vertical speed IAS wants this cycle (``speed.Hold``),
        inside the vertical-speed limits, and never away from ``ALTSEL`` when
        ``ALT`` is armed: a mode set toward an altitude changes altitude
        toward it (AC 25.1329-1C para 64f, p. 47), as VS never passes it. At
        too little power for the climb, the speed falls to the protection's
        minimum, which may then descend (9.7)."""
        if inp["IAS"] is None or inp["TAS"] is None or inp["VS"] is None:
            self.ias_fpm = None
            return
        lo, hi = self.vs_limits
        if self._ias_armed(inp):
            if inp["ALTSEL"] > inp["ALT"]:
                lo = max(lo, 0.0)
            else:
                hi = min(hi, 0.0)
        target = self._ias_target(inp, now)
        if abs(inp["IAS"] - target) <= IAS_HELD_KT and self.speed.apart_since is None:
            self.ias_held_vs = inp["VS"]
        clipped = self._clipped_way(self.fd_cmd[1]) if self.fd_cmd is not None else 0
        self.ias_fpm = self.ias_hold.rate(inp["VS"], inp["IAS"], self.speed.ias_rate, target,
                                          inp["TAS"], now, lo, hi, held=bool(self.spd_hold),
                                          clipped=clipped)
        self._ias_power_cue(inp, target, now)

    def _ias_power_cue(self, inp, target, now):
        """AERO's option (2) on fix-gateway#856: the ALT SEL rule holds the
        altitude and lets the speed go, and the pilot is told what to do,
        once: "IAS: add power" slow with ALT SEL above, "IAS: reduce power"
        fast with it below. A window opens when the rule is holding the rate
        and the speed is first ``laws.IAS_SHORT_KT`` short on that side. The
        cue is said once the window is ``laws.IAS_SHORT_S`` old, the speed is
        still that short, and it has closed less than
        ``laws.IAS_SHORT_CLOSING_KTS`` times the window over it: judged over
        the window, not cycle by cycle, so a noisy needle does not restart it
        (Safety and Compliance, C3: a 1 s rate gate never fired with 0.5 kt
        of needle noise). A window that closed more is a recovery, and opens
        again from there; a level acceleration gaining at the power's rate is
        one. It closes only when the speed is back within ``IAS_HELD_KT`` or
        ALT is no longer armed. Never said over a speed protection caution
        (#803's masking): it waits while one is up."""
        wanted, ias = self.ias_hold.wanted, inp["IAS"]
        armed = self._ias_armed(inp)
        if not armed or abs(ias - target) <= IAS_HELD_KT:
            if self.ias_cue is not None and self.msg == self.ias_cue:
                self.msg = ""
            self.ias_cue = self.ias_short = self.ias_short_f = None
            return
        above = inp["ALTSEL"] > inp["ALT"]
        side = "add" if above else "reduce"
        raw = target - ias if above else ias - target
        # The shortfall the window reads, through a first-order lag of
        # laws.IAS_SHORT_TAU_S: two single samples 10 s apart carried the
        # needle's noise into the 1 kt they are judged on.
        prev = self.ias_short_f
        if prev is None or prev[0] != side:
            short = raw
        else:
            short = laws.lag(prev[1], raw, now - prev[2], laws.IAS_SHORT_TAU_S)
        self.ias_short_f = (side, short, now)
        if self.ias_short is None or self.ias_short[0] != side:
            holding = wanted is not None and (wanted < 0 if above else wanted > 0)
            if holding and short >= laws.IAS_SHORT_KT:
                self.ias_short = (side, now, short)     # the window opens
            return
        _side, since, short0 = self.ias_short
        if now - since < laws.IAS_SHORT_S - 1e-6:
            return
        if short0 - short >= laws.IAS_SHORT_CLOSING_KTS * (now - since):
            self.ias_short = (side, now, short)         # recovering: again from here
            return
        text = "IAS: {} power".format(side)
        if (short < laws.IAS_SHORT_KT or self.ias_cue == text
                or self.spd.state in (speed.LOW, speed.HIGH) or self.spd_hold):
            return
        self.ias_cue = text
        self.log.warning("guidance: %s: IAS %.0f kt held by ALT SEL, %.0f kt selected",
                         text, ias, target)
        self.status["speed"].append(text)
        self._say(text, now)

    def _nav_laws(self, inp, now):
        """NAV with no guidance drops to ROL, wings level holding the track,
        never a held stale course (4.5); armed, it disarms. Armed with
        guidance, it captures within reach of the path, closing. Another
        source on the HSI, or its radio retuned, is a loss too (VORNAV1); on
        a VOR a flag is flown through only as the station passage allows."""
        nav, why = self._nav(inp)
        radio = self._radio()
        now_src = ("GPS", None) if radio is None else ("VOR", radio)
        if self.nav_src is not None and now_src != self.nav_src[:2]:
            nav, why = None, "nav source changed"
        if nav is not None:
            why = self._source_changed(nav)
            if why is None and nav.src[2] is not None:
                self.nav_src = nav.src
            elif why is not None:
                nav = None
        if self.lat == "VOR" and self.station is None:
            self.station = Station(cone_s=self.vor_cone_s)     # restored to VOR
        if nav is not None and self.lat == "VOR":
            why = self.station.update(now, nav.dtk, nav.xtk, nav.tf, nav.flag)
            if why is not None:
                nav = None
            else:
                self._flag_said(nav, now)
        elif nav is not None and nav.flag:
            nav, why = None, nav.flag
        if nav is None:
            if self.lat in NAV_MODES:
                text = "NAV lost: {}".format(why)
                self.log.warning("guidance: %s: ROL", text)
                self.status["nav"].append(text)
                self._say(text, now)
                # Not restorable: a ROL the inner loop does not take must
                # never return to a course with no guidance behind it.
                self._set_lat("ROL", inp, now, before=Snapshot("ROL", None, None, None))
            else:
                self.lat_arm = ""
                self._say("NAV disarmed: {}".format(why), now)
            return
        if nav.heading:
            if nav.confirmed:
                self._heading_said(nav, inp, now)
        else:
            self.hdg_said = None
        if self.lat_arm and self.lat_pending is None and not nav.heading \
                and self._nav_captures(nav, inp):
            self.log.info("guidance: NAV captured %.2f %s from the %s", nav.xtk,
                          "deg" if nav.mode == "VOR" else "nm",
                          "course" if nav.mode == "VOR" else "path")
            self._set_lat(nav.mode, inp, now)

    def _heading_said(self, nav, inp, now):
        """MISSHDG1: NAV flying a coded heading is said once per heading leg
        while NAV is on, "NAV: heading 340", and never over another message."""
        hdg = int(round(laws.true_to_mag(nav.dtk, inp["MAGVAR"]))) % 360 or 360
        if self.lat != "GPS" or self.hdg_said == hdg:
            return
        self.hdg_said = hdg
        if not self.msg:
            self._say("NAV: heading {:03d}".format(hdg), now)

    def _flag_said(self, nav, now):
        """A flag flown through is said on APMSG once per flag clock (the
        station's, which runs until the signal has been good for 3 s), kept
        there while it is the message shown, and cleared when that clock
        clears; a loss replaces it (Safety and Compliance, AER-9200: the
        coupling is dead reckoning on the course while it shows). It never
        overwrites another message, a speed caution above all: it waits for
        APMSG to be empty and then shows again (AER-9205)."""
        text = "NAV{} flagged: holding course".format(nav.src[1] + 1)
        clock = self.station.flag_at
        if clock is None:
            if self.flag_for is not None and self.msg == text:
                self.msg = ""
            self.flag_for = None
            return
        if self.flag_for != clock:
            self.flag_for = clock
            self.log.warning("guidance: %s", text)
            self.status["nav"].append(text)
        if self.msg in ("", text):
            self.msg, self.msg_until = text, now + autopilot.MSG_HOLD_S

    def _capture(self, inp, now):
        """Section 4.4, from VS or IAS. From IAS the rate is the airplane's,
        then the capture's own (``cap_rate``)."""
        if self.vert == "IAS":
            armed = self._ias_armed(inp)
            rate = self.cap_rate if self.capturing else laws.round_to(inp["VS"], 1)
        else:
            rate, _limit, armed = self._vs_target(inp)
        sel = inp["ALTSEL"]
        if self.capturing:
            if sel != self.cap_target:
                # 64g(2)(g): a new ALTSEL cancels the capture.
                self.capturing, target = False, self.cap_target
                self.cap_target = None
                if sel is not None and rate and (sel - inp["ALT"]) * rate > 0:
                    self._say("Capture cancelled: ALT SEL changed", now)
                else:
                    self._say("ALT SEL behind: holding altitude", now)
                    self._set_vert("ALT", inp, now)
                self.log.info("guidance: capture of %s cancelled", target)
                return
            h = self.cap_target - inp["ALT"]
            if abs(h) <= CAPTURE_DONE_FT and abs(inp["VS"]) < CAPTURE_DONE_FPM:
                self.log.info("guidance: captured %d ft", self.cap_target)
                self.overshoot = [self.cap_target, 1 if self.cap_rate > 0 else -1,
                                  now + OVERSHOOT_WATCH_S, 0.0]
                self.capturing = False
                self.vert = self.vert_shown = "ALT"
                self.altref = int(self.cap_target)
                self.cap_target = None
                self.vert_watch = Vertical(None, self.altref, now)
            return
        if armed and laws.capture_starts(sel - inp["ALT"], rate, self.tau):
            self.capturing, self.cap_target, self.cap_rate = True, int(sel), rate
            self.vert_watch = None
            self.log.info("guidance: capturing %d ft from %.0f ft at %+d fpm",
                          sel, inp["ALT"], rate)

    def _watch_overshoot(self, inp, now):
        """Section 4.4: the capture's overshoot past ALTSEL, measured."""
        if self.overshoot is None:
            return
        target, sign, until, worst = self.overshoot
        past = (inp["ALT"] - target) * sign
        self.overshoot[3] = max(worst, past)
        if now >= until or self.vert != "ALT" or self.altref != target:
            text = "capture at %d ft: overshoot %.0f ft" % (target, self.overshoot[3])
            self.log.info("guidance: %s", text)
            self.status["captures"].append(text)
            self.overshoot = None

    # ------------------------------------------------------------------
    # Targets to the inner loop
    # ------------------------------------------------------------------
    def _bank(self, inp):
        return laws.bank_limit(inp["TAS"], self.bank_max, self.std_rate, self.no_airspeed_bank)

    def _stall_speed(self):
        """(stall speed, why) for the floor's gate and the speed protection:
        the larger of the stated one and the profile's ``IAS`` Vs and Vs0
        (clean Vs1 is the higher, so it holds in any flap setting). The
        profile's count only as the owner set them, never as the package
        ships them (``db_item.owner_aux``: default.ini's Vs 45 is no one's
        airplane; STALLPROF1, AER-8909). It needs a clean stall speed, the
        stated one or the profile's Vs: Vs0 only raises it, and alone, the
        flapped stall, would set the minimum below 1.3 x the clean stall
        (review on AER-8937, R1). None, and why, with none, or with Vs0
        above Vs: bad data."""
        item = self._item("IAS")
        aux = getattr(item, "aux", {}) or {}
        own = getattr(item, "owner_aux", aux.get)
        vs, vs0 = aux.get("Vs"), aux.get("Vs0")
        if vs is not None and vs0 is not None and vs0 > vs:
            return None, "IAS.Vs0 {} above IAS.Vs {}".format(vs0, vs)
        clean = [v for v in (own("Vs"), self.nav_floor_vs) if v is not None and v > 0]
        flapped = own("Vs0")
        flapped = flapped if flapped is not None and flapped > 0 else None
        if not clean:
            if flapped is not None:
                return None, "IAS.Vs0 alone is the flapped stall; the profile sets no IAS.Vs"
            return None, "no stall speed (stall_vs_kias unset, and the profile sets no IAS.Vs)"
        return max(clean + ([flapped] if flapped is not None else [])), None

    def _floor_vs(self):
        """The stall speed the floor's gate uses (``_stall_speed``), with a
        log line each time what it says about the profile changes."""
        use, why = self._stall_speed()
        note = None
        if use is None:
            note = "{}: NAV floor off".format(why)
        elif self.nav_floor_vs is not None and use > self.nav_floor_vs:
            note = "IAS.Vs {} above nav_floor_vs_kias {}: gate uses {}".format(
                self._item("IAS").aux.get("Vs"), self.nav_floor_vs, use)
        if note != self.floor_note:
            self.floor_note = note
            if note:
                self.log.warning("guidance: %s", note)
        return use

    def _vne(self):
        """(Vne, why) for the over-speed side: the profile's ``IAS`` Vne as
        the owner set it, never the package's (default.ini's 140)."""
        item = self._item("IAS")
        aux = getattr(item, "aux", {}) or {}
        vne = getattr(item, "owner_aux", aux.get)("Vne")
        if vne is None or vne <= 0:
            return None, "no Vne (the profile sets no IAS.Vne)"
        return vne, None

    def _speed(self, inp, now):
        """Section 9.7: this cycle's speed verdict (``speed.Speed``). Each
        key by name, for the register's scan. The load factor is the bank's,
        as the floor's gate takes it: a gust's g must not move the limit."""
        has = self.speed_keys
        var, trk = inp["MAGVAR"], inp["TRACK"]
        if "WINDSPD" in has and "WINDDIR" in has and var is not None:
            self.speed.learn_wind(self._valid("WINDSPD"), self._valid("WINDDIR"), now)
        vstall, low_why = self._stall_speed()
        vne, high_why = self._vne()
        off = []
        if low_why:
            off.append("minimum speed off: " + low_why)
        if high_why:
            off.append("maximum speed off: " + high_why)
        # The AOA cross-check's calibration is this airplane's or none: a
        # shipped AOA.0g and Stall (default.ini's -1 and 15.5) put the AOA's
        # speed 15% off at cruise on the bench's SR22 (AER-8909, sp2), and the
        # protection stood in miscompare from the engage to 78 KIAS.
        aoa, aoa_0g, aoa_stall = None, None, None
        if "AOA" in has:
            aoa = self._valid("AOA")
            item = self._item("AOA")
            aoa_aux = getattr(item, "aux", {}) or {}
            own = getattr(item, "owner_aux", aoa_aux.get)
            aoa_0g, aoa_stall = own("0g"), own("Stall")
            if aoa is not None and (aoa_0g is None or aoa_stall is None):
                off.append("AOA cross-check off: no AOA.0g and Stall of this airplane's")
        self.spd_why = "; ".join(off) or None
        roll = inp["ROLL"]
        s = {"IAS": inp["IAS"], "TAS": inp["TAS"], "VS": inp["VS"],
             "GS": self._valid("GS") if "GS" in has else None,
             "TRACKM": laws.true_to_mag(trk, var) if trk is not None and var is not None else None,
             "AOA": aoa, "AOA0G": aoa_0g, "AOASTALL": aoa_stall,
             "N": laws.load_factor(roll) if roll is not None else 1.0,
             "VSTALL": vstall, "VNE": vne}
        self.spd = self.speed.update(s, now)

    def _speed_say(self, now):
        """APMSG and the log, once for each change in what the speed
        protection is doing while the autopilot or flight director is on."""
        if not (self.eng or self.fd):
            self.spd_said = self.spd_sides = None
            return
        v = self.spd
        # A side not configured: logged once for each change, saying which
        # side and why, not on APMSG, where it would hide every engage's own
        # news on a simulator. Both off is in the status too.
        why = self.spd_why
        if why != self.spd_sides:
            self.spd_sides = why
            if why:
                self.log.warning("guidance: Speed protection: %s", why)
        if v is speed.OFF:
            self.spd_off = "Speed protection off: " + (why or "not configured")
            self.spd_said = None
            return
        self.spd_off = None
        if v.state == speed.MISCOMPARE:
            text = "Speed protection off: {}".format(v.why)
        elif self.spd_hold == "min":
            text = "Min speed: holding {:.0f} kt".format(v.vmin)
        elif self.spd_hold == "max":
            text = "Max speed: holding {:.0f} kt".format(v.vmax)
        elif v.state == speed.LOW:
            text = "Speed low: add power"
        elif v.state == speed.HIGH:
            text = "Speed high: reduce power"
        else:
            text = None
        if text == self.spd_said:
            return
        self.spd_said = text
        if text is None:
            return
        self.log.warning("guidance: %s", text)
        self.status["speed"].append(text)
        self._say(text, now)

    def _nav_floor(self, inp, now):
        """The bank NAV's floor allows this cycle: the lesser of the floor
        and the stall-limited bank acos((k * Vs / IAS)^2), on an IAS that
        falls at once and rises over 2 s. It opens only once that IAS is
        NAV_FLOOR_OPEN_KT past the floor's gate, and closes when it adds
        nothing over standard rate. 0 with no valid IAS or stall speed: a
        speed gate on when NAV may add load at low speed, not stall
        protection."""
        ias = inp["IAS"]
        vs = self._floor_vs() if self.nav_bank_floor > 0 else None
        if ias is None or vs is None or ias <= 0:
            self.gate_ias, self.gate_t, self.floor_open = None, None, False
            return 0.0
        dt = 0.0 if self.gate_t is None else now - self.gate_t
        self.gate_ias = laws.ias_for_gate(self.gate_ias, ias, dt)
        self.gate_t = now
        k, floor = self.nav_floor_k, min(self.nav_bank_floor, self.bank_max)
        allowed = min(floor, laws.stall_bank(self.gate_ias, vs, k))
        if not self.floor_open:
            gate = laws.floor_gate_kt(floor, vs, k) + laws.NAV_FLOOR_OPEN_KT
            self.floor_open = self.gate_ias >= gate
        elif allowed <= self._bank(inp):
            self.floor_open = False
        return round(allowed, 1) if self.floor_open else 0.0

    def _lateral(self, inp):
        if not inp["ok"]:
            return None
        bank = self._bank(inp)
        if self.lat in ("ROL", "LVL"):
            trk = self.trk_hold if self.trk_hold is not None else inp["TRACK"]
            return Target("TRK", (round(trk, 1) % 360.0, bank))
        if self.lat == "HDG":
            bug, var = inp["HEADBUG"], inp["MAGVAR"]
            if var is None:
                return None
            head = inp["HEAD"]
            if head is None:
                head = laws.true_to_mag(inp["TRACK"], var)
            if bug is None:
                bug = self.last_bug
            elif self.last_bug is not None and bug != self.last_bug:
                self.turn_dir = laws.long_way(self.last_bug, bug, head, self.turn_dir)
            self.last_bug = bug
            hdg, self.turn_dir = laws.heading_to_fly(bug, head, self.turn_dir)
            self.hdg_sent = hdg
            return Target("HDG", (round(laws.mag_to_true(hdg, var), 1) % 360.0, bank))
        if self.lat in NAV_MODES:
            nav, _why = self._nav(inp)
            if nav is None or nav.mode != self.lat \
                    or (nav.flag and (self.station is None or not self.station.holding)):
                return None     # _nav_laws drops to ROL this cycle
            self.nav_heading = nav.heading
            if nav.heading and not nav.confirmed:
                return self.nav_target      # held for the cycle; None sends nothing new
            if nav.heading:
                # MISSHDG1: a coded heading, flown as HDG is, the coded way
                # round while the engine says that turn is owed.
                var = inp["MAGVAR"]
                head = inp["HEAD"] if inp["HEAD"] is not None else laws.true_to_mag(inp["TRACK"], var)
                hdg, _turn = laws.heading_to_fly(laws.true_to_mag(nav.dtk, var), head, nav.turn)
                self.nav_trk = round(laws.mag_to_true(hdg, var), 1) % 360.0
                self.nav_target = Target("HDG", (self.nav_trk, max(bank, inp.get("NAVFLOOR", 0.0))))
                return self.nav_target
            self.nav_trk = round(self._nav_track(nav, self.clock()), 1) % 360.0
            self.nav_target = Target("TRK", (self.nav_trk, max(bank, inp.get("NAVFLOOR", 0.0))))
            return self.nav_target
        return None

    def _vertical(self, inp):
        return self._limit_target(self._protect(self._mode_vertical(inp), inp))

    def _limit_target(self, t):
        """VSLIM1: a vertical target's rate inside the limits, whatever
        asked for it (the selection is already held so, the speed
        protection's bound is not). Logged once while it lasts."""
        if t is None or t.verb != "VS":
            self.vs_clipped = None
            return t
        rate = int(self._vs_limited(t.values[0]))
        if rate == t.values[0]:
            self.vs_clipped = None
            return t
        if self.vs_clipped is None:
            self.log.warning("guidance: VS %d held at the limit, %d", t.values[0], rate)
        self.vs_clipped = rate
        return Target("VS", (rate, t.values[1]))

    def _protect(self, t, inp):
        """Section 9.7: the mode's vertical target, bounded by the speed
        protection's ceiling and floor. While a bound is flown the inner loop
        is sent a vertical speed, toward the mode's own altitude when the
        rate is that way, else toward the end of the range: at idle, ALT and
        LVL give up altitude to hold the minimum speed. The mode shown does
        not change, and the mode's own target returns as the speed allows."""
        v = self.spd
        self.spd_hold = None
        if t is None or (v.ceiling is None and v.floor is None) or not (self.eng or self.fd):
            return t
        alt = inp["ALT"]
        want = self._rate_to_fly(t, alt)
        if v.ceiling is not None and want > v.ceiling:
            rate, self.spd_hold = v.ceiling, "min"
        elif v.floor is not None and want < v.floor:
            rate, self.spd_hold = v.floor, "max"
        else:
            return t
        if t.verb == "IAS":
            goal = inp["ALTSEL"] if self._ias_armed(inp) else None
        else:
            goal = t.values[0] if t.verb == "ALT" else t.values[1]
        lo, hi = inner_loop.ALT_RANGE
        rate = int(round(rate))
        if rate > 0:
            limit = goal if goal is not None and goal > alt else hi
        else:
            # Never 0: "VS 0" holds its limit, which here may be far below.
            rate = min(rate, -1)
            limit = goal if goal is not None and goal < alt else lo
        return Target("VS", (rate, int(limit)))

    def _mode_vertical(self, inp):
        if not inp["ok"]:
            return None
        if self.vert == "ALT" or (self.vert == "LVL" and self.lvl_alt):
            return Target("ALT", (self.altref,))
        if self.vert == "LVL":
            # Fixed at the press, never re-taken from the airplane: a target
            # that follows a climb never stops it (the SITL rehearsal,
            # AER-8434; 3.1's F10). At attitude level our law flies 0 fpm and
            # does not come back (ATTX1), and the target is the provider's
            # bound (9.11), so it is where our arrest stops.
            return Target("VS", (0, self.lvl_stop if self._flies_pitch() else self.lvl_from))
        if self.vert == "VS":
            rate, limit, _armed = self._vs_target(inp)
            if self.capturing:
                rate = laws.capture_rate(self.cap_target - inp["ALT"], rate, self.tau)
                limit = self.cap_target
            return Target("VS", (rate, limit))
        if self.vert == "IAS":
            if self.capturing:
                rate = laws.capture_rate(self.cap_target - inp["ALT"], self.cap_rate, self.tau)
                return Target("VS", (rate, self.cap_target))
            if self.ias_sel is None:
                return None
            return Target("IAS", (self._ias_target(inp),))
        return None

    def _send_lateral(self, inp, now, shaped_only=False):
        t = self._lateral(inp)
        if t is not None:
            shaped = self._shape(t, inp)
            if shaped_only and shaped == t and not self.shaped:
                return
            self.shaped = shaped != t
            self._send(shaped)

    def _send_vertical(self, inp, now):
        t = self._vertical(inp)
        if t is not None:
            self._send(t)

    def _send_targets(self, inp, now):
        self._send_lateral(inp, now)
        self._send_vertical(inp, now)
        self.spd_sent = self.spd_hold
        self.last_send = now

    def _send_attitude(self, inp, now):
        """Section 3.6.1: to an inner loop engaged at attitude level on
        either axis, the pitch and bank our own laws command toward the
        targets just sent, every cycle, ``ILPCMD`` first: the inner loop
        takes the pair on the ``ILRCMD`` write. The autopilot flies the
        flight director. The targets still go, so the inner loop echoes what
        the command is for and the mode shown is still the mode taken.

        Written only from a cycle in which every feedback state of the law
        was written within ``inner_loop.LAW_AGE_S`` and ``TRACK`` and
        ``TAS`` within ``inner_loop.ATT_LOSS_S`` (``LAW_KEYS``,
        ``LIVE_KEYS``). With no
        command (an input lost or old, no ``TAS``) none is written: the
        inner loop lets go after ``inner_loop.ATT_LOSS_S``, and that is an
        automatic disconnect."""
        if self.levels is None or not self.levels.attitude or self.fd_cmd is None:
            return
        stale = self._stale_input(inp, now)
        if stale is not None:
            key, age = stale
            if self.law_stale != key:
                self.law_stale = key
                self.log.warning("guidance: no attitude command: %s is %.2f s old", key, age)
            return
        if self.law_stale is not None:
            self.law_stale = None
            self.log.info("guidance: attitude commands again")
        roll, pitch = self.fd_cmd
        w = self.parent.db_write
        pitch = max(-inner_loop.PITCH_MAX, min(inner_loop.PITCH_MAX, pitch))
        if not self.att_sent:
            self.first_cmd_at = now
        self.att_sent.append((now, pitch))
        while now - self.att_sent[0][0] > ECHO_S + 1e-6:
            self.att_sent.popleft()
        w("ILPCMD", pitch)
        w("ILRCMD", max(-inner_loop.BANK_MAX, min(inner_loop.BANK_MAX, roll)))

    def _stale_input(self, inp, now):
        """(key, age) for the first input of the attitude command's laws
        past its bound this cycle, or None. The age is measured from the
        value's own write, not its key's tol: ``VS`` and ``TAS`` have a tol
        of 2 s (3.6.1). It is the later of the database's age and the time
        since this computer first saw that write, so a test's clock and the
        gateway's both count."""
        ages = {}
        for key in LAW_KEYS + LIVE_KEYS + ("HEAD", "IAS") + ((PATH_KEY,) if self.path_key else ()):
            # Every candidate each cycle, so a write is seen when it comes,
            # even of a key that counts only now.
            item = self._item(key)
            seen = self.stamps.get(key)
            if seen is None or seen[0] != item.timestamp:
                seen = self.stamps[key] = (item.timestamp, now)
            ages[key] = max(now - seen[1], item.age / 1000.0)
        keys = [(k, inner_loop.LAW_AGE_S) for k in LAW_KEYS]
        if (self.lat == "HDG" or (self.lat == "GPS" and self.nav_heading)) and inp["HEAD"] is not None:
            keys.append(("HEAD", inner_loop.LAW_AGE_S))
        if inp.get("VPATH") is not None:
            keys.append((PATH_KEY, inner_loop.LAW_AGE_S))
        if self.spd_hold or self.vert == "IAS" or (self.lat in NAV_MODES and inp.get("NAVFLOOR", 0.0) > 0):
            keys.append(("IAS", inner_loop.LAW_AGE_S))
        keys += [(k, inner_loop.ATT_LOSS_S) for k in LIVE_KEYS]
        for key, bound in keys:
            if ages[key] > bound:
                return key, ages[key]
        return None

    # ------------------------------------------------------------------
    # Verification: did the inner loop take it (section 7.1)
    # ------------------------------------------------------------------
    def _echoed(self, axis, held_text, now, since=None):
        """Does the inner loop's ILLAT or ILVERT echo a target sent in the
        last ``take_s``, and since ``since`` when given?"""
        try:
            held = parse_target(held_text)
        except Exception:
            return False
        if held is None:
            return False
        return any(now - at <= self.take_s and (since is None or at >= since)
                   and echoes(sent, held) for at, sent in self.sent[axis])

    def _verify(self, il, now):
        if self.engaging is not None:
            since = self.engaging.at
            lat_ok = self._echoed("lat", il["ILLAT"], now, since)
            vert_ok = self._echoed("vert", il["ILVERT"], now, since)
            if il["ILENG"] and lat_ok and vert_ok:
                # ILMON1: the last gate before engaged. The levels are picked
                # again while engaging (_watch_inner), so an ILCAPS that gains
                # PATT or RATT after the press is held to the contract here.
                why = self._contract_refusal(il)
                if why:
                    what = self.engaging.what
                    self.log.warning("guidance: %s refused at engage: %s", what, why)
                    self._send(inner_loop.DISENGAGE)
                    self._stop()
                    self.levels = None
                    self._say("{} refused: {}".format(what, why), now)
                    return
                self.log.info("guidance: %s: engaged", self.engaging.what)
                self.engaging = None
                self.eng = True
                self.fd = True          # FD comes on with the autopilot
                self.fd_air_lost = False    # FDAIR1: the autopilot's check judges afresh
                self.lat_shown, self.vert_shown = self.lat, self.vert
                self.lat_pending = self.vert_pending = None
                self._hold_to_tier(il, now)
            elif now >= self.engaging.deadline:
                what = self.engaging.what
                why = il["ILMSG"] or ("not taken by the inner loop")
                self.log.warning("guidance: %s not taken: %s", what, why)
                self._send(inner_loop.DISENGAGE)
                self._stop()
                self._say("{} not taken: {}".format(what, why), now)
            return
        for axis in ("lat", "vert"):
            pending = getattr(self, axis + "_pending")
            if pending is None:
                continue
            ok = self._echoed(axis, il["IL" + axis.upper()], now, pending.at)
            if ok:
                setattr(self, axis + "_shown", pending.what)
                setattr(self, axis + "_pending", None)
                self.log.info("guidance: %s taken", pending.what)
            elif now >= pending.deadline:
                setattr(self, axis + "_pending", None)
                self._restore(axis, pending.before)
                self._say("{} not taken by the inner loop".format(pending.what), now)
                self.log.warning("guidance: %s not taken: restored %s",
                                 pending.what, pending.before.mode)

    def _restore(self, axis, snap):
        if axis == "lat":
            self.lat, self.trk_hold, self.turn_dir = snap.mode, snap.trk_hold, snap.turn_dir
        else:
            self.vert, self.vs_zero_alt = snap.mode, snap.vs_zero_alt

    # ------------------------------------------------------------------
    # The monitors (sections 7.2, 7.3, 9.6)
    # ------------------------------------------------------------------
    def _monitor(self, inp, il, now):
        lost = [k for k in MONITORED if inp[k] is None]
        lost += [k for k in ("ILAROLL", "ILAPITCH", "ILDATUM") if il[k] is None]
        if lost:
            if not self.monitor_lost:
                self.monitor_lost = True
                self._say("Monitor lost: {}".format(",".join(lost)), now)
        else:
            self.monitor_lost = False
        if inp["ROLL"] is not None and inp["PITCH"] is not None:
            if self._watch_envelope(inp, now):
                return
        if inp["ok"] and il["ILAROLL"] is not None and il["ILAPITCH"] is not None \
                and il["ILDATUM"] is not None:
            self._watch_miscompare(inp, il, now)
        else:
            self.miscompare = Miscompare()
            self.active["miscompare"] = False
        if not inp["ok"]:
            return
        self._watch_lateral(inp, now)
        self._watch_vertical(inp, now)
        self._compare(il, now)
        self._watch_response(inp, il, now)
        # A target that stops echoing while engaged is a mistrack (7.1).
        for axis, name in (("lat", self.lat_shown), ("vert", self.vert_shown)):
            if getattr(self, axis + "_pending") is not None:
                continue
            if self._echoed(axis, il["IL" + axis.upper()], now):
                self.echo_flag[axis] = None
                continue
            since = self.echo_flag.get(axis)
            if since is None:
                self.echo_flag[axis] = now
            elif since is not True and now - since >= self.take_s:
                self.echo_flag[axis] = True
                self._mistrack(name, "target not echoed", now)

    def _watch_air_data(self, inp, now):
        """ATTLAW2: the air-data response check (``monitor.AirData``), while
        our own law flies the pitch: ``VS`` against the geometric vertical
        speed of ``VPATH`` and ``GS`` where they are written, else against
        ``ANORM`` integrated, with ``ALONG`` where it is valid (AIRLAG1).
        With neither, no check, said once in the log
        and on the status; the inner loop keeps its own (9.11). Air data lost
        stops the command: an automatic disconnect, "Air data lost", as the
        inner loop's own check does (``doc/own_inner_loop.md`` section 4: no
        hold attitude is safe at every power). The flight director stays on
        without its bars (FDAIR1). Each key by name, for the register's
        scan."""
        if not inp["ok"]:
            return
        if self.air is None:
            self.air = AirData(now)
        why = self._air_check(self.air, inp, now)
        if why is None:
            return
        self.log.warning("guidance: air data lost: %s", why)
        self.status["air"].append(why)
        self._auto_disconnect("Air data lost", now, send=True)
        self.fd_air_lost = self.fd

    def _watch_fd_air_data(self, inp, now):
        """FDAIR1: the same check while the flight director is on alone. Its
        bars chase a frozen static as the law does engaged, and a pilot who
        follows them flies the same dive, which the frozen altimeter and VSI
        agree with. Air data lost takes the bars away (``FDPITCH`` and
        ``FDROLL`` go old, as with no command) and says "Air data lost"; the
        modes stay. They come back with FD off and on, or an engage taken,
        whose own check then judges afresh. After a disconnect it goes on
        with the autopilot's (``_stop``). While an engage is pending the
        bars come back and neither check runs, for the take time only: the
        engaged check judges once it is taken, and an engage not taken
        leaves the loss held, so the bars go again."""
        if not inp["ok"] or self.fd_air_lost:
            return
        if self.fd_air is None:
            self.fd_air = AirData(now)
        elif self.fd_air.last is not None and now <= self.fd_air.last:
            return      # handed over this cycle, already judged
        why = self._air_check(self.fd_air, inp, now)
        if why is None:
            return
        self.log.warning("guidance: air data lost, flight director bars removed: %s", why)
        self.status["air"].append(why)
        self.fd_air_lost = True
        self._say("Air data lost", now)

    def _air_check(self, air, inp, now):
        """``air.check`` on this cycle's inputs, its reference logged as it
        changes: None, or the text of a loss."""
        geo = None
        if inp.get("VPATH") is not None and inp.get("GS") is not None:
            geo = (float(inp["GS"]) * laws.KT_TO_MPS * math.tan(math.radians(inp["VPATH"]))
                   / laws.FPM_TO_MPS)
        anorm = self._valid("ANORM") if self.anorm_key else None
        along = self._valid("ALONG") if self.along_key else None
        why = air.check(inp["VS"], now, geo=geo, anorm=anorm, roll=inp["ROLL"],
                        pitch=inp["PITCH"], along=along)
        said = air.source or "off: no VPATH with GS, and no ANORM"
        if said != self.air_said:
            self.air_said = said
            self.log.info("guidance: air-data check %s", said if air.source is None
                          else "on " + ("the flight path" if said == "path" else "ANORM"))
        return why

    def _watch_envelope(self, inp, now):
        """Section 9.6 item 3. True when it tripped and disengaged."""
        if self.envelope is None:
            self.envelope = Envelope(self.bank_max, inp["ROLL"], inp["PITCH"], now)
            return False
        why = self.envelope.check(inp["ROLL"], inp["PITCH"], now)
        if why is None:
            return False
        text = "AP LIMIT: {}".format(why)
        self.status["limits"].append(text)
        self.limit = True
        self._auto_disconnect(text, now, send=True)
        return True

    def _watch_miscompare(self, inp, il, now):
        """Section 9.6 item 2 and section 3.1."""
        why = self.miscompare.check(il["ILAROLL"], il["ILAPITCH"], il["ILDATUM"],
                                    inp["ROLL"], inp["PITCH"], now)
        if why is not None and not self.active["miscompare"]:
            text = "AP MISCOMPARE: {}".format(why)
            self.log.warning("guidance: %s", text)
            self.status["miscompares"].append(text)
            self._say(text, now)
        self.active["miscompare"] = why is not None

    def _watch_lateral(self, inp, now):
        if self.lat_pending is not None:
            return
        if self.lat in ("ROL", "LVL"):
            if self.trk_hold is None:
                self.lat_watch = None
                return
            want = self.trk_hold
        elif self.lat == "HDG" and self.hdg_sent is not None and inp["MAGVAR"] is not None:
            want = laws.mag_to_true(self.hdg_sent, inp["MAGVAR"])
        elif self.lat in NAV_MODES and self.nav_trk is not None:
            want = self.nav_trk
        else:
            return
        # MISSHDG1: a coded heading is judged against the heading flown, not
        # the track, so a crosswind's drift is not read as a mistrack.
        flown = inp["TRACK"]
        if self.lat == "GPS" and self.nav_heading and inp["HEAD"] is not None:
            flown = laws.mag_to_true(inp["HEAD"], inp["MAGVAR"])
        w = self.lat_watch
        if w is None or abs(laws.wrap180(w.deg - want)) > HDG_REWATCH_DEG:
            rate = self.roll_rate if self._rate_limited() else 0.0
            self.lat_watch = Lateral(want, self._bank(inp), flown, now,
                                     inp["ROLL"], rate, self._turn_gain(inp))
            self.active["lat"] = False
            return
        w.target(want, now, moving_ok=self.lat in MOVING_TARGET_MODES)
        why = w.check(inp["ROLL"], flown, now)
        self.active["lat"] = why is not None
        if why and w.flagged != why[0]:
            w.flagged = why[0]
            self._mistrack(self.lat_shown, why[1], now)

    def _watch_vertical(self, inp, now):
        if self.vert_pending is not None or self.capturing:
            return
        if self.vert != "LVL":
            self.arrest = None
        if self.spd_hold:
            # The speed protection flies a bound, not the mode's target: it
            # says so on APMSG and CAS, and the mode is judged again after.
            self.vert_watch = None
            self.active["vert"] = False
            return
        if self.vert == "VS":
            rate = int(inp["VSSEL"] or 0)
            w = self.vert_watch
            if w is None or w.alt is not None or w.rate != rate:
                self.vert_watch = Vertical(rate, None, now)
                self.active["vert"] = False
                return
        elif self.vert == "ALT" or (self.vert == "LVL" and self.lvl_alt):
            w = self.vert_watch
            if w is None or w.alt != self.altref:
                self.vert_watch = Vertical(None, self.altref, now)
                self.active["vert"] = False
                return
        elif self.vert == "LVL":
            # APMON1: LVL's 0 fpm, judged as an arrest from the press.
            self.vert_watch = None
            if self.arrest is None:
                self.arrest = Arrest(inp["VS"], now)
            why = self.arrest.check(inp["ROLL"], inp["VS"], now, inp["PITCH"])
            self.active["vert"] = self.arrest.active
            if why:
                self._mistrack(self.vert_shown, why, now)
            return
        else:
            self.vert_watch = None
            self.active["vert"] = False
            return
        why = w.check(inp["ALT"], inp["VS"], now, inp["PITCH"])
        if why is None and w.flagged == "diverging":
            w.flagged = None        # a later divergence on the same target is said again
        self.active["vert"] = why is not None
        if why and w.flagged != why[0]:
            w.flagged = why[0]
            self._mistrack(self.vert_shown, why[1], now)

    def _compare(self, il, now):
        """Section 7.2's last row: the inner loop's command against our own
        laws' on the same targets."""
        if self.fd_cmd is None or il["ILROLL"] is None or il["ILPITCH"] is None \
                or self.lat_pending is not None or self.vert_pending is not None:
            self.compare = Compare()
            self.active["compare"] = False
            return
        # Not on an axis flown at attitude level: there ILROLL or ILPITCH is
        # the FD law's own command, clipped, and the attitude row judges it.
        lvl = self.levels
        fd_roll = il["ILROLL"] if lvl is not None and lvl.roll == ATTITUDE else self.fd_cmd[0]
        fd_pitch = il["ILPITCH"] if lvl is not None and lvl.pitch == ATTITUDE else self.fd_cmd[1]
        why = self.compare.check(il["ILROLL"], il["ILPITCH"], fd_roll, fd_pitch, now)
        self.active["compare"] = self.compare.flagged     # AP MISTRACK while apart
        if why:
            axis, text = why
            self._mistrack(self.lat_shown if axis == "lat" else self.vert_shown, text, now)

    def _watch_response(self, inp, il, now):
        """Section 7.2's attitude row (9.11 item 4): on each axis the inner
        loop flies at attitude level, the EFIS's attitude against its
        command as flown through ``(s+1)^-2``."""
        lvl = self.levels
        axes = () if lvl is None else tuple(
            a for a, level in (("lat", lvl.roll), ("vert", lvl.pitch)) if level == ATTITUDE)
        if not axes or il["ILROLL"] is None or il["ILPITCH"] is None:
            self.response = None
            self.active["response"] = False
            return
        if self.response is None:
            self.response = Response(inp["ROLL"], inp["PITCH"], now)
        why = self.response.check(axes, il["ILROLL"], il["ILPITCH"], inp["ROLL"], inp["PITCH"], now)
        self.active["response"] = self.response.active
        if why:
            axis, text = why
            self._mistrack(self.lat_shown if axis == "lat" else self.vert_shown, text, now)

    def _mistrack(self, mode, why, now):
        text = "{} mistrack: {}".format(mode, why)
        self.log.warning("guidance: %s", text)
        self.status["mistracks"].append(text)
        self._say(text, now)

    # ------------------------------------------------------------------
    # The flight director (section 5)
    # ------------------------------------------------------------------
    def _fd_law(self, inp):
        """(roll, pitch) our own laws command toward the targets the inner
        loop is, or would be, sent; None without the inputs to compute it.
        The roll is the roll command, slewed (ROLLIN1)."""
        if not inp["ok"] or inp["TAS"] is None:
            return None
        lat, vert = self._lateral(inp), self._vertical(inp)
        if lat is None or vert is None:
            return None
        roll = self._wish(lat, inp)
        if self.roll_ref is not None and self._rate_limited():
            roll = self.roll_ref
        want = self._rate_to_fly(vert, inp["ALT"])
        if vert.verb == "ALT":
            want = self._entry(vert.values[0], want, inp)
        else:
            self.entry = None
        if self.vert == "LVL" and not self.lvl_alt and self.spd_hold is None:
            # LVL stops the climb or descent (4.6): 0 fpm, not a return to
            # the altitude at the press, which asked for a climb while the
            # airplane still went down (ATTX1).
            want = 0.0
        return round(roll, 2), round(self._pitch(inp, want), 2)

    def _rate_to_fly(self, t, alt):
        """The vertical speed the target ``t`` asks for now. At attitude
        level ALT holds on our own flight-path loop's tau (ALTTAU1,
        ``laws.alt_rate``); otherwise, and for VS, ``laws.rate_to_fly`` on
        the capture's, the law the provider flies the targets with."""
        if t.verb == "ALT" and self._flies_pitch():
            return laws.alt_rate(t.values[0] - alt)
        if t.verb == "IAS":
            return self.ias_fpm or 0.0      # ILOOP5: _ias_law's, this cycle
        return laws.rate_to_fly(t.verb, t.values, alt, self.tau)

    def _entry(self, target, want, inp):
        """ATTLAW2: ALT's rate wanted under its entry clamp
        (``laws.entry_clamp``). A new ALT target is an entry; the clamp
        starts at the rate wanted then, when that is toward the target."""
        h = target - inp["ALT"]
        if self.entry is None or self.entry[0] != target:
            ref = self.vlaw[0] if self.vlaw is not None else inp["VS"]
            self.entry = (target, abs(ref) if ref * h > 0 else None)
        rate, clamp = laws.entry_clamp(self.entry[1], h, want)
        self.entry = (target, clamp)
        return rate

    def _pitch(self, inp, want):
        """ATTLAW1: the pitch for ``want`` fpm (``laws.fd_pitch``). The rate
        flown toward moves at the normal acceleration limit, larger in LVL
        and ALT, which stop a climb or descent, and slows as it arrives; the
        trim integrates once it is near. The path flown is ``VPATH`` while an inertial source
        writes it, else the vertical speed's. ``VPATH`` is against the ground
        (``atan2(VS, GS)``) and the law against the air, so with a valid ``GS``
        it is taken back to the air (ATTLAW3), or a wind starts the trim
        degrees out. An indicator lags (X-Plane's
        by about a second, ATTLAW1's first flight), and a law closed on it
        alone overshoots a large change. The trim integrates on the vertical
        speed, the rate the pilot selected. It starts on the airplane: the
        path it has, and the trim of the pitch it has. Engaged on an inner
        loop that flies its own law to the targets, this one only runs
        beside it for the comparison (7.2): its trim then follows the
        airplane, never winds against a pitch nobody is flying.

        ATTLAW2 (3.6.4): the protections that moved with the law. The rate
        moves at the speed bound's 0.2 g while one is flown, and at the
        recovery's +0.5 / -0.3 g in the recovery band (``laws.RecoveryBand``)
        until that slew arrives. In the band or in LVL, banked past 30 deg,
        it follows the path the airplane has, so the law adds no pull until
        the wings come back: unload, roll level, then pull. At attitude level, a pitch
        the inner loop flies past every command just sent is its own limit,
        and the trim is back-calculated to it (``laws.clipped``), so nothing
        winds against it and the law leaves it as soon as it asks less."""
        now = self.clock()
        # TASGAIN1: the gain is a speed the cross-check can defend.
        vs, tas = inp["VS"], self.speed.law_tas(inp["TAS"])
        air = laws.path_angle(vs, tas)
        path = inp["VPATH"] if inp.get("VPATH") is not None else air
        if inp.get("VPATH") is not None and inp.get("GS") is not None:
            path = laws.air_path(path, inp["GS"], tas)      # ATTLAW3
        band = self.band.update(inp["ROLL"], inp["PITCH"], now)
        # LVL is the recovery wherever it is pressed (4.6): its order holds
        # from 45 deg of bank, on the band's edge, as well as inside it.
        unload = (band or self.vert == "LVL") and abs(inp["ROLL"]) > laws.UNLOAD_BANK_DEG
        beside = (self.eng or self.engaging) and not self._flies_pitch()
        if self.vlaw is None:
            ref = laws.rate_of(path, tas)
            model, trim = path, inp["PITCH"] - path
            dt = lead = 0.0
            moved = None
        else:
            ref0, model0, trim, at = self.vlaw
            dt = max(0.0, now - at)
            up, down = self._accel(band, ref0, want)
            if unload:
                # No pull while banked: the path the airplane has (ATTLAW2).
                ref, model, lead = laws.rate_of(path, tas), path, 0.0
                moved = None
                self.pull_in = 0.0
            else:
                # The pull comes in over the lead's time, so the lead does
                # not step the command as the wings pass 30 deg (X-Plane: +3.6
                # deg in one cycle at 0.25 g, flight b1).
                self.pull_in = min(1.0, self.pull_in + dt / laws.PATH_LEAD_S)
                up, down = up * max(self.pull_in, 0.05), down * max(self.pull_in, 0.05)
                ref = laws.rate_toward(ref0, want, dt, up, down)
                lead = (laws.path_angle(ref, tas) - laws.path_angle(ref0, tas)) / dt if dt > 0 else 0.0
                model = laws.lag(model0, laws.path_angle(ref, tas), dt, laws.PATH_LAG_S)
                moved = (ref0, model0)
        if beside:
            trim = inp["PITCH"] - path
        elif self._flies_pitch():
            trim = self._back_calc(trim, now)

        def law(ref, model, lead):
            return laws.fd_pitch(trim, laws.path_angle(ref, tas), model, path, lead, dt,
                                 integrate=(abs(want - ref) < laws.PATH_NEAR_FPM
                                            and not beside and not unload),
                                 air_deg=air)
        pitch, new_trim = law(ref, model, lead)
        into = self._clipped_way(pitch)
        if into and moved is not None and not beside:
            # ATTLAW2, anti-windup: the rate wanted stops where it would
            # drive the command further into a clip, ours or the inner loop's,
            # and stays free the other way. Its lagged path follows it, so
            # never passes it.
            ref0, model0 = moved
            if (ref - ref0) * into > 0:
                ref, lead = ref0, 0.0
                model = laws.lag(model0, laws.path_angle(ref, tas), dt, laws.PATH_LAG_S)
                pitch, new_trim = law(ref, model, lead)
        self.vlaw = (ref, model, new_trim, now)
        return pitch

    def _clipped_way(self, pitch):
        """ATTLAW2: +1 or -1 while the pitch command is held at a limit at
        the top or the bottom, ours (``laws.FD_PITCH_MAX_DEG``) or the inner
        loop's (``ILPITCH`` this cycle, ``_back_calc``); else 0."""
        if abs(pitch) >= laws.FD_PITCH_MAX_DEG - 1e-6:
            return 1 if pitch > 0 else -1
        if self.clip:
            return -1 if self.clip > 0 else 1
        return 0

    def _accel(self, band, ref, want):
        """ATTLAW2: the (up, down) normal acceleration, g, the rate wanted
        moves at this cycle. The recovery's is held until its slew arrives,
        so the lead does not step at the band's edge."""
        # A new mode or target is a new slew, at its own rate (AERO on #801).
        aim = (self.vert, self.lvl_alt, self.altref, self.capturing, self._target("VSSEL"),
               self.ias_sel)
        if band:
            self.slew_g, self.slew_aim = (laws.RECOVERY_UP_G, laws.RECOVERY_DOWN_G), aim
        elif self.slew_g is not None and (abs(want - ref) < 1.0 or aim != self.slew_aim):
            self.slew_g = None
        if self.slew_g is not None:
            return self.slew_g
        if self.spd_hold:
            g = laws.SPEED_ACCEL_G
        elif self.vert in ("LVL", "ALT"):
            g = laws.ARREST_ACCEL_G
        else:
            g = laws.VERT_ACCEL_G
        return g, g

    def _back_calc(self, trim, now):
        """ATTLAW2: the trim back-calculated to the pitch the inner loop
        flies, ``ILPITCH``, when that is past every command just sent: the
        provider's limits are across the bus from the trim (3.6.4). Each clip
        is logged once, from its start.

        Only a limit moves the trim. A clip is one when it has held over
        ``laws.CLIP_HELD_S``, with ``ILPITCH`` itself moving toward the
        commands at less than ``laws.CLIP_CLOSING_DPS``. Otherwise the inner
        loop is slewing toward the command (its recovery starts at the
        airplane's pitch), and the trim is not moved; the rate wanted still
        stops going further into it (``_clipped_way``). Judged on
        ``ILPITCH``'s own motion over a span that holds a fresh echo at 5 Hz
        with one lost, because an echo unchanged between cycles reads as
        held. Back-
        calculated to a slew, LVL from 26 deg nose down on ILOOP2's core
        wound the trim toward the dive and took 24 s to level, and 33 s with
        a 5 Hz echo (AERO, AER-9216). ``ILPITCH`` is not judged for
        ``ECHO_S`` after an engagement's first command: until then it may
        still be the provider's pre-engage value."""
        flown = self._valid("ILPITCH")
        clip = 0.0
        if self.first_cmd_at is not None and now - self.first_cmd_at >= ECHO_S - 1e-6:
            clip = laws.clipped(flown, [p for _t, p in self.att_sent])
        if clip and not self.clip:
            text = "the inner loop clips the pitch command by %+.1f deg" % clip
            self.log.warning("guidance: %s: the trim follows it", text)
            self.status["clips"].append(text)
        seen = self.clip_seen
        if not clip or clip * self.clip <= 0:
            seen.clear()
        self.clip = clip
        if not clip:
            return trim
        seen.append((now, flown))
        while len(seen) > 1 and now - seen[1][0] >= laws.CLIP_HELD_S - 1e-6:
            seen.popleft()
        span = now - seen[0][0]
        if span < laws.CLIP_HELD_S - 1e-6:
            return trim
        toward = (flown - seen[0][1]) * (-1.0 if clip > 0 else 1.0)
        if toward >= laws.CLIP_CLOSING_DPS * span:
            return trim                 # slewing toward the command
        return max(-laws.PATH_TRIM_MAX_DEG, min(laws.PATH_TRIM_MAX_DEG, trim + clip))

    # ------------------------------------------------------------------
    # The roll command (ROLLIN1)
    # ------------------------------------------------------------------
    @staticmethod
    def _now_deg(verb, inp):
        """The airplane's heading (true) for HDG, its track for TRK."""
        if verb == "HDG" and inp["HEAD"] is not None:
            return laws.mag_to_true(inp["HEAD"], inp["MAGVAR"])
        return inp["TRACK"]

    def _wish(self, lat, inp):
        """The FD law's bank toward a lateral target, unslewed. Its limit
        leaves room for the bank the inner loop flies past a command
        (ATTLAW1), so the bank flown stays inside the target's.

        Where our law flies the bank (attitude level, or the flight director
        alone) it is the turn-rate law (``laws.turn_roll``, ILOOP4). Engaged
        on a provider that flies the target, the fixed gain stays: the roll
        command only shapes that provider's own law, and a command below its
        gain would let its bank step up where the ramp ends (ROLLIN1)."""
        deg, bank = lat.values
        limit = bank / (1.0 + self._bank_over())
        now_deg = self._now_deg(lat.verb, inp)
        if self._target_roll():
            return laws.fd_roll(deg, now_deg, limit)
        return laws.turn_roll(deg, now_deg, limit, inp["TAS"])

    def _target_roll(self):
        """Engaged or engaging on an inner loop that flies the lateral target
        with its own law."""
        return (bool(self.eng or self.engaging) and self.levels is not None
                and self.levels.roll != ATTITUDE)

    def _turn_gain(self, inp):
        """The bank per degree of error ``_wish`` asks near the target."""
        return laws.FD_BANK_GAIN if self._target_roll() else laws.turn_gain(inp["TAS"])

    def _rate_limited(self):
        """LVL keeps the inner loop's full roll rate (4.6): it is the
        recovery."""
        return self.roll_rate > 0 and self.lat != "LVL"

    def _roll(self, inp, now):
        """Move the roll command toward the FD law's bank, at the roll rate
        outside LVL. It starts at the airplane's bank."""
        lat = self._lateral(inp)
        if lat is None or inp["ROLL"] is None:
            return
        wish = self._wish(lat, inp)
        if self.roll_ref is None:
            self.roll_ref = float(inp["ROLL"])
        elif not self._rate_limited():
            self.roll_ref = wish
        else:
            dt = max(0.0, now - self.roll_at)
            self.roll_ref = laws.slew(self.roll_ref, wish, self.roll_rate * dt)
        self.roll_at = now

    def _shape(self, t, inp):
        """The lateral target as sent: shaped so the inner loop's bank moves
        no faster than the roll command (``laws.shape_turn``), outside LVL."""
        if not self._rate_limited() or not inp["ok"]:
            return t
        if self.roll_ref is None:
            self.roll_ref, self.roll_at = float(inp["ROLL"]), self.clock()
        now_deg = self._now_deg(t.verb, inp)
        deg, bank = laws.shape_turn(t.values[0], t.values[1], now_deg, self.roll_ref,
                                    self._wish(t, inp), self.roll_rate)
        if (deg, bank) == (t.values[0] % 360.0, t.values[1]):
            return t
        return Target(t.verb, (round(deg, 1) % 360.0, bank))

    def _bars(self, il):
        """FDROLL and FDPITCH, every cycle, only from a fresh command: the
        inner loop's while engaged, our own laws' with the flight director
        alone. Nothing written goes old in 1 s: stale is removed, not frozen."""
        w = self.parent.db_write
        if self.eng:
            if il["ILROLL"] is not None and il["ILPITCH"] is not None:
                w("FDROLL", il["ILROLL"])
                w("FDPITCH", il["ILPITCH"])
        elif self.fd and self.fd_cmd is not None:
            w("FDROLL", self.fd_cmd[0])
            w("FDPITCH", self.fd_cmd[1])

    # ------------------------------------------------------------------
    # The state keys
    # ------------------------------------------------------------------
    def _watch_trim(self, inp, il, now):
        """Section 9.9: AP TRIM, the way to trim, while the autopilot holds
        a steady pitch effort. Said once on APMSG as it rises; it never
        touches the engage or a disconnect."""
        was = self.trim_state
        self.trim_state = self.trim.update(il["ILPEFF"], inp["ROLL"], self.eng, now)
        if self.trim_state == trim.NONE or self.trim_state == was:
            return
        way = "nose up" if self.trim_state == trim.NOSE_UP else "nose down"
        text = "AP TRIM: trim {}, the autopilot holds {:.0f}% {}".format(
            way, abs(self.trim.effort), way)
        self.log.warning("guidance: %s", text)
        self.status["trim"].append(text)
        self._say(text, now)

    def _verdicts(self):
        """APMISTRK, APMISCMP, APLIMIT."""
        if self.limit and not self.disc_latched:
            self.limit = False      # acknowledged: the heartbeat resumes
        mistrack = self.eng and (
            self.monitor_lost or self.active["lat"] or self.active["vert"]
            or self.active["compare"] or self.active["response"]
            or True in self.echo_flag.values())
        return (bool(mistrack), bool(self.eng and self.active["miscompare"]), self.limit)

    def _heartbeat(self):
        """APHBEAT: bumped at the end of each cycle that ran, but not while
        AP LIMIT holds (section 9.5)."""
        if self.limit:
            return
        if self.hbeat is None:
            # Above what is on the bus: a restart under a running gateway
            # must not repeat a count the clutch driver has seen.
            self.hbeat = int(self._read("APHBEAT") or 0)
        self.hbeat = self.hbeat + 1 if self.hbeat < HBEAT_MAX else 1
        self.parent.db_write("APHBEAT", self.hbeat)

    def _publish(self, inp, il, now):
        self._disc_expire(now)
        if self.msg and now >= self.msg_until:
            self.msg = ""
        caps = self._caps(il)
        msg = self.msg
        if not msg and "AP" not in caps and il["ILMSG"]:
            msg = il["ILMSG"]
        if not msg and self.fd and not self.eng and self.fd_air_lost:
            msg = "Air data lost"   # FDAIR1: up while the bars are away, below any other
        if not msg and self.fd and not self.eng and self.fd_cmd is None:
            msg = "FD: no command"
        on = self.eng or self.fd
        armed = ""
        if on and self.vert_shown == "VS" and not self.capturing and inp["ok"]:
            armed = "ALT" if self._vs_target(dict(inp))[2] else ""
        elif on and self.vert_shown == "IAS" and not self.capturing and inp["ok"]:
            armed = "ALT" if self._ias_armed(inp) else ""
        state = (self.eng, self.fd, self.lat_shown if on else "",
                 self.vert_shown if on else "", armed,
                 bool(on and self.capturing), caps, msg,
                 self.disc_latched, self.disc_src, self.altref,
                 self.lat_arm if on else "", self._verdicts(),
                 self.spd.state if on else speed.NORMAL,
                 self.trim_state if self.eng else trim.NONE)
        if (state == self.published and self.last_write is not None
                and now - self.last_write < REFRESH_S):
            return
        w = self.parent.db_write
        w("APENG", self.eng)
        # FGCFD: the flight director on its own (section 5). It is on
        # whenever the autopilot is, and may be on without it.
        w("FDENG", on)
        w("YDENG", False)
        w("APLAT", state[2])
        w("APLATARM", state[11])
        w("APVERT", state[3])
        w("APVERTARM", armed)
        w("APALTCAP", state[5])
        if on and self.altref is not None and (
                self.vert_shown == "ALT" or (self.vert_shown == "LVL" and self.lvl_alt)):
            w("APALTREF", int(self.altref))
        w("APCAPS", ",".join(caps))
        w("APMSG", msg[:64])
        # APDISC commits the pair: the cause first on set, last on clear.
        if self.disc_latched:
            w("APDISCSRC", self.disc_src)
            w("APDISC", True)
        else:
            w("APDISC", False)
            w("APDISCSRC", "")
        mistrack, miscompare, limit = state[-3]
        w("APMISTRK", mistrack)
        w("APMISCMP", miscompare)
        w("APLIMIT", limit)
        w("APSPD", state[-2])
        w("APTRIM", state[-1])
        self.published, self.last_write = state, now

    def close(self):
        if self.enabled and (self.eng or self.engaging):
            self._send(inner_loop.DISENGAGE)
        super().close()
