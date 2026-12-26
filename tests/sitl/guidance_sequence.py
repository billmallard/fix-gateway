#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI2 (fix-gateway#629): the guidance computer's APCMD sequence, flown on
#  any inner loop (doc/flight_guidance.md sections 3.5, 4 and 7).
#
"""One scripted pilot's sequence through the guidance computer, and its checks.

The sequence is the pilot's side only: it presses on ``APCMD`` and sets
``HEADBUG``, ``ALTSEL`` and ``VSSEL``, as the Tessera AUTOPILOT page and the
pyEfis controls do, and it banks the airplane by hand while the autopilot is
off. It reads the guidance computer's state keys (``AP*``), the inner loop's
(``IL*``) and the EFIS's own sensors. The ``guidance`` plugin runs on the same
bus, over the stand-in in the ordinary test run and over ArduPlane SITL in the
CI job; nothing here names ArduPilot (``tools/check_guidance_imports.py``).

1. ``AP``: engaged in ``ROL`` and ``VS`` at the current rate, ``VSSEL`` synced
   (section 4.2, D2).
2. ``HDG`` through two turns: the bug 90 deg right, then 120 deg left, each
   rolled into and out of at the guidance computer's roll rate (ROLLIN1).
3. ``ALT``: pressed 20 s into a ``VS`` -500 descent, it holds the altitude
   it had, to 10 ft, never ``ALTSEL``.
4. ``VS`` +500 to an ``ALTSEL`` 500 ft up, with the capture (4.4): it starts
   within the law's distance, the commanded rate rounds off, the target
   never passes ``ALTSEL``, and the overshoot is inside the 50 ft budget.
5. ``LVL`` from a bank: ``DISC``, the pilot banks by hand, ``LVL`` engages and
   levels on both axes (4.6).
6. ``DISC``: off, the pilot's, and the alert clears itself.

Every mode change is checked as section 7.1 asks (the mode is shown only once
the inner loop has taken it), and every segment as 7.2 asks (the airplane
does it, on the EFIS's sensors, and the guidance computer says no mistrack).
Each new text on ``APMSG`` or ``ILMSG`` is kept as a NOTE with its time.

The bus is the inner-loop sequence's (``inner_loop_sequence.py``) with the
guidance plugin running on it, plus:

- ``write(key, value)`` the pilot's head writing a key;
- ``pilot_bank(deg)`` the pilot, autopilot off, banks right past ``deg`` by
  hand and holds the stick there: the bank reached, or None;
- ``pilot_release()`` the stick let go;
- ``pilot_throttle(pct)`` the pilot's lever, None for cruise. A pitch-only
  inner loop cannot climb on cruise power (section 4.7): on SITL's plane at the
  harness's 50% it held about 250 fpm and the guidance computer rightly said
  "VS mistrack". So the pilot sets climb power for the climb and cruise power
  again at the level-off, as a pilot does. The descent comes before the climb,
  from steady cruise power: after climb power, ArduPlane's own throttle model
  sat at idle and a -500 fpm descent never started (THR0's question, 4.7).
"""

from fixgw.inner_loop import parse_target
from fixgw.plugins.guidance import laws
from tests.sitl import inner_loop_sequence as base
from tests.sitl.inner_loop_sequence import FAIL, NOTE, PASS, VOID, wrap180  # noqa: F401

GUIDANCE = True         # run.py starts the guidance plugin on the bus

POLL_S = base.POLL_S

# Limits, the brief's where it has one. The same numbers hold on the stand-in
# and on SITL's own plane model.
CAPS = "AP,FD,LVL,HDG,NAV,VS,ALT,DISC"  # section 6: stage 1 (D3), FGCFD's FD, SITLNAV1's NAV
CAPS_WAIT_S = 60.0
TAKE_S = 3.0            # 7.1: taken within 2 s; shown within a poll of that
SYNC_FPM = 150.0        # D2: VSSEL to 100 fpm of the rate, plus a poll's change
SHOWN_LAG_S = 0.5      # APENG true with ILENG not true: at most a tick or two
MODE_LAG_S = 2.5        # a mode shown that the inner loop's target disagrees with
TURNS = (90, -120)      # deg of bug, as SITLAP1's bench session
BANK_EXPECT_S = 5.0     # 7.2: bank toward the target, half the limit, in 5 s
# ROLLIN1 (fix-gateway#719): the roll rate, as the change over ROLL_WINDOW_S.
# The command (ILROLL) leads the ramp by its limit's lead and a poll; the
# airplane (ROLL) adds its own response.
ROLL_WINDOW_S = 1.0
ROLL_CMD_MAX_DPS = 1.5 * laws.ROLL_RATE_DPS
ROLL_MAX_DPS = 2.0 * laws.ROLL_RATE_DPS
ECHO_DEG = 1.0          # 7.1: an echo within 1 deg and 20 ft
ECHO_FT = 20.0
HEADING_S = 90.0        # a turn to on heading, within HEADING_DEG
HEADING_DEG = 5.0
HOLD_S = 10.0           # a hold watched this long after each segment
HOLD_DEG = 5.0          # 7.2: heading hold within 5 deg
CLIMB = 500             # ft, to the preselect
RATE = 500              # fpm
CLIMB_POWER = 75        # percent, the pilot's lever for the climb
RATE_S = 15.0           # 7.2: within 30% or 200 fpm (the larger) after 15 s
RATE_TOL = max(0.3 * RATE, 200.0)
TAU_S = 2 * 5.8         # 4.4: tau, twice the inner loop's lag (guidance.yaml)
CAPTURE_START_S = 180.0
CAPTURE_DONE_S = 120.0
CAPTURE_FROM = (0.75, 1.25)     # the capture starts between these times |r| tau out
ROUND_OFF = 0.8         # the commanded rate falls below this fraction of VSSEL
OVERSHOOT_FT = 50.0     # 4.4: the overshoot budget (D5)
OVERSHOOT_WATCH_S = 30.0
DESCENT_S = 20.0        # ALT: pressed this long into a descent
ALT_ROUND_FT = 10       # 4.4: ALT holds the altitude to 10 ft
ALT_PRESS_FT = 30.0     # APALTREF within this of ALT at the press
ALT_HOLD_FT = 100.0     # 7.2: altitude hold within 100 ft
LEVEL_OFF_S = 30.0
LEVEL_OFF_FPM = 200.0
PILOT_BANK = 30.0       # deg, the pilot's bank before LVL
LVL_S = 30.0            # LVL to level on both axes
LVL_BANK_DEG = 3.0      # 4.6: level is a bank under 3 deg
LVL_FPM = 200.0
LVL_WORSE_DEG = 10.0    # after LVL is taken, the bank never grows past this
DISC_CLEAR_S = 8.0      # APDISC's pilot alert clears itself (pilot_disc_s 5)


def roll_rate(samples, window=ROLL_WINDOW_S):
    """The largest |change| per second of a bank over ``window`` or more, from
    (t, deg) samples; None with no window's worth of them."""
    worst, j = None, 0
    for i, (t, deg) in enumerate(samples):
        while j + 1 < i and t - samples[j + 1][0] >= window:
            j += 1
        t0, deg0 = samples[j]
        if t - t0 < window or deg != deg or deg0 != deg0:
            continue
        rate = abs(deg - deg0) / (t - t0)
        worst = rate if worst is None else max(worst, rate)
    return None if worst is None else round(worst, 2)


def synced(vssel, rates):
    """D2: ``VSSEL`` is a rate to 100 fpm, within SYNC_FPM of one of the VS
    readings from the press to APENG. The guidance computer syncs from the VS
    it reads at the press; an airplane still pitching up reads VS hundreds of
    fpm higher by APENG (fix-gateway#651: VSSEL 200 from VS 244, 409 at APENG).
    """
    return (vssel is not None and vssel % 100 == 0
            and any(abs(vssel - vs) <= SYNC_FPM for vs in rates))


def target(text):
    try:
        return parse_target(text)
    except Exception:
        return None


# What each mode shown flies on the inner loop (sections 4.2 to 4.6).
LATERAL = {"ROL": ("TRK",), "LVL": ("TRK",), "HDG": ("HDG",)}
VERTICAL = {"VS": ("VS",), "ALT": ("ALT",), "LVL": ("VS", "ALT")}


class Sequence(base.Sequence):
    def __init__(self, bus):
        super().__init__(bus)
        self.said = {}              # APMSG and ILMSG, the last text seen
        self.mistracks = []         # (t, text) said on APMSG
        self.unshown = [None, 0.0]  # APENG without ILENG: since, longest
        self.disagree = {}          # axis -> [since, longest, what]

    # ------------------------------------------------------------------
    # The bus, and what is watched at every poll
    # ------------------------------------------------------------------
    def press(self, verb):
        line = self.text("APCMD").split()
        seq = int(line[0]) if line and line[0].isdigit() else 0
        self.bus.write("APCMD", "%d %s" % (seq + 1, verb))
        self.bus.say("press %s" % verb)

    def set(self, key, value):
        self.bus.write(key, value)
        self.bus.say("set %s %s" % (key, value))

    def tick(self):
        """One poll: a note of each new text on APMSG and ILMSG, and the
        watch of 7.1. The guidance computer sends to the inner loop; the
        sequence never does."""
        now = self.bus.now()
        for key in ("APMSG", "ILMSG"):
            msg = self.text(key)
            if msg == self.said.get(key, ""):
                continue
            self.said[key] = msg
            if msg:
                self.results.append({"name": key, "result": NOTE, "t": round(now, 1), key: msg})
                self.bus.say("NOTE %s %r" % (key, msg))
                if key == "APMSG" and "mistrack" in msg.lower():
                    self.mistracks.append((round(now, 1), msg))
        self._watch_shown(now)
        self.bus.sleep(POLL_S)

    def _watch_shown(self, now):
        """7.1, the mode shown is the mode taken: APENG only with ILENG, and
        each axis's mode only over an inner-loop target of its kind."""
        eng = self.bus.read("APENG") is True
        bad = eng and self.bus.read("ILENG") is not True
        self._held(self.unshown, bad, now)
        for axis, modes, key in (("lat", LATERAL, "ILLAT"), ("vert", VERTICAL, "ILVERT")):
            shown = self.text("APLAT" if axis == "lat" else "APVERT")
            held = target(self.text(key))
            wrong = eng and shown in modes and (held is None or held.verb not in modes[shown])
            state = self.disagree.setdefault(axis, [None, 0.0, ""])
            if self._held(state, wrong, now) and wrong:
                state[2] = "%s shown over %s %r" % (shown, key, self.text(key))

    @staticmethod
    def _held(state, cond, now):
        """Track how long ``cond`` has held; True when this is its longest."""
        if not cond:
            state[0] = None
            return False
        if state[0] is None:
            state[0] = now
        if now - state[0] > state[1]:
            state[1] = now - state[0]
            return True
        return False

    def no_mistrack(self, name, since):
        said = [m for t, m in self.mistracks if t >= since]
        self.check("%s: no mistrack said" % name, not said, APMSG=said)

    def echo_hdg(self, deg):
        held = target(self.text("ILLAT"))
        return (held is not None and held.verb == "HDG"
                and abs(wrap180(held.values[0] - deg)) <= ECHO_DEG)

    def shown(self, name, key, want, since):
        """A mode change, shown within TAKE_S (7.1)."""
        took = self.until(lambda: self.text(key) == want, TAKE_S)
        self.check("%s: %s %s" % (name, key, want), took is not None, s=took,
                   limit_s=TAKE_S, got=self.text(key), APMSG=self.text("APMSG"))
        return took is not None

    # ------------------------------------------------------------------
    # The sequence
    # ------------------------------------------------------------------
    def run(self):
        if not self.setup():
            return self.results
        steps = (self.engage, self.turns, self.alt_hold, self.capture, self.lvl, self.disc)
        for step in steps:
            if not step():
                break
        if self.bus.read("APENG") is True:
            self.press("DISC")
            self.hold(1.0)
        self.check("the mode shown was the mode taken: APENG only with ILENG",
                   self.unshown[1] <= SHOWN_LAG_S, longest_s=round(self.unshown[1], 1),
                   limit_s=SHOWN_LAG_S)
        for axis in ("lat", "vert"):
            since, longest, what = self.disagree.get(axis, [None, 0.0, ""])
            self.check("the mode shown was the mode taken: %s" % axis, longest <= MODE_LAG_S,
                       longest_s=round(longest, 1), limit_s=MODE_LAG_S, worst=what)
        return self.results

    def setup(self):
        offered = self.until(lambda: self.text("APCAPS") == CAPS, CAPS_WAIT_S)
        if offered is None:
            self.void("setup", "APCAPS %r never offered %s (ILCAPS %r, APMSG %r)" % (
                self.text("APCAPS"), CAPS, self.text("ILCAPS"), self.text("APMSG")))
            return False
        for key in ("ROLL", "PITCH", "TRACK", "HEAD", "ALT", "VS", "TAS"):
            if not self.bus.valid(key):
                self.void("setup", "the EFIS's %s is not valid" % key)
                return False
        if self.bus.read("APENG") is not False or self.bus.read("ILENG"):
            self.void("setup", "engaged before AP (APENG %r, ILENG %r)" % (
                self.bus.read("APENG"), self.bus.read("ILENG")))
            return False
        if abs(self.num("ROLL")) > 10.0:
            self.void("setup", "not wings level: ROLL %.1f" % self.num("ROLL"))
            return False
        self.bus.say("setup: APCAPS %s, HEAD %.1f, ALT %.0f, VS %.0f, TAS %.0f" % (
            self.text("APCAPS"), self.num("HEAD"), self.num("ALT"), self.num("VS"),
            self.num("TAS")))
        return True

    def engage(self):
        t0 = self.bus.now()
        self.set("HEADBUG", float(round(self.num("HEAD")) % 360))
        self.set("ALTSEL", int(round(self.num("ALT") / 100.0) * 100 + CLIMB))
        rates = [self.num("VS")]    # VS from the press to APENG: the sync is from one of them
        self.press("AP")
        took = self.until(lambda: self.bus.read("APENG") is True, TAKE_S,
                          lambda: rates.append(self.num("VS")))
        self.check("AP: APENG true", took is not None, s=took, limit_s=TAKE_S,
                   APMSG=self.text("APMSG"), ILMSG=self.text("ILMSG"))
        if took is None:
            return False
        lat, vert = self.text("APLAT"), self.text("APVERT")
        self.check("AP: engaged in ROL and VS", (lat, vert) == ("ROL", "VS"),
                   APLAT=lat, APVERT=vert)
        rates.append(self.num("VS"))
        vssel, altsel = self.bus.read("VSSEL"), self.bus.read("ALTSEL")
        self.check("AP: VSSEL synced to the rate, to 100 fpm", synced(vssel, rates),
                   VSSEL=vssel, VS=rates[-1], VS_from=min(rates), VS_to=max(rates))
        armed = "ALT" if vssel and (altsel - self.num("ALT")) * vssel > 0 else ""
        self.check("AP: APVERTARM %r" % armed, self.text("APVERTARM") == armed,
                   APVERTARM=self.text("APVERTARM"), VSSEL=vssel, ALTSEL=altsel)
        self.check("AP: the flight director comes on with it", self.bus.read("FDENG") is True,
                   FDENG=self.bus.read("FDENG"))
        self.hold(5.0)
        self.no_mistrack("AP", t0)
        return True

    def turns(self):
        for turn in TURNS:
            t0 = self.bus.now()
            name = "HDG %+d" % turn
            bug = float((round(self.num("HEAD")) + turn) % 360)
            self.set("HEADBUG", bug)
            if self.text("APLAT") != "HDG":
                self.press("HDG")
                if not self.shown(name, "APLAT", "HDG", t0):
                    return False
            sense = 1 if turn > 0 else -1
            # HEADBUG is magnetic, the inner loop's heading true (4.3).
            true_bug = (bug - self.num("MAGVAR")) % 360.0
            # The bank limit the mode flies at (4.3). ILLAT's limit is the
            # roll-in's while it rolls in (ROLLIN1), so it is not read here.
            limit = laws.bank_limit(self.num("TAS"))
            rolls = []

            def sample():
                rolls.append((self.bus.now(), self.num("ROLL"), self.num("ILROLL")))

            echo = self.until(lambda: self.echo_hdg(true_bug), TAKE_S, sample)
            self.check("%s: ILLAT is HDG %05.1f true" % (name, true_bug), echo is not None,
                       s=echo, ILLAT=self.text("ILLAT"))
            banked = self.until(lambda: sense * self.num("ROLL") >= limit / 2.0, BANK_EXPECT_S,
                                sample)
            self.check("%s: banks toward it, half the %.1f deg limit" % (name, limit),
                       banked is not None, s=banked, limit_s=BANK_EXPECT_S,
                       ROLL=self.num("ROLL"))
            worst = [0.0]

            def bound():
                worst[0] = max(worst[0], abs(self.num("ROLL")))
                sample()

            on = self.until(lambda: abs(wrap180(self.num("HEAD") - bug)) < HEADING_DEG
                            and abs(self.num("ROLL")) < HOLD_DEG, HEADING_S, bound)
            self.check("%s: on heading %03d within %g deg, wings level" % (name, bug, HEADING_DEG),
                       on is not None, s=on, limit_s=HEADING_S, HEAD=self.num("HEAD"),
                       ROLL=self.num("ROLL"))
            self.check("%s: bank never past the limit by 5 deg" % name,
                       worst[0] <= limit + 5.0, worst_deg=round(worst[0], 1), limit_deg=limit)
            cmd = roll_rate([(t, c) for t, _r, c in rolls])
            self.check("%s: commanded roll rate at most %g deg/s" % (name, ROLL_CMD_MAX_DPS),
                       cmd is not None and cmd <= ROLL_CMD_MAX_DPS, worst_dps=cmd)
            flown = roll_rate([(t, r) for t, r, _c in rolls])
            self.check("%s: roll rate at most %g deg/s" % (name, ROLL_MAX_DPS),
                       flown is not None and flown <= ROLL_MAX_DPS, worst_dps=flown)
            far = [0.0]

            def off():
                far[0] = max(far[0], abs(wrap180(self.num("HEAD") - bug)))

            self.hold(HOLD_S, off)
            self.check("%s: holds the heading within %g deg for %g s" % (name, HOLD_DEG, HOLD_S),
                       on is not None and far[0] <= HOLD_DEG, worst_deg=round(far[0], 1))
            self.no_mistrack(name, t0)
        return True

    def capture(self):
        t0 = self.bus.now()
        name = "VS %+d to ALTSEL" % RATE
        sel = int(round(self.num("ALT") / 100.0) * 100 + CLIMB)
        self.set("ALTSEL", sel)
        self.set("VSSEL", RATE)
        self.bus.pilot_throttle(CLIMB_POWER)
        if self.text("APVERT") != "VS":
            self.press("VS")
            if not self.shown(name, "APVERT", "VS", t0):
                return False
        armed = self.until(lambda: self.text("APVERTARM") == "ALT", TAKE_S)
        self.check("%s: ALT armed" % name, armed is not None, s=armed,
                   APVERTARM=self.text("APVERTARM"))
        seen = self.until(lambda: abs(self.num("VS") - RATE) <= RATE_TOL, RATE_S)
        self.check("%s: VS within 30%% or 200 fpm in %g s" % (name, RATE_S), seen is not None,
                   s=seen, limit_s=RATE_S, VS=self.num("VS"))
        passed = [0.0]          # the inner loop's target past ALTSEL, worst
        low = [abs(RATE)]       # the lowest rate commanded during the capture

        def watch():
            held = target(self.text("ILVERT"))
            if held is None:
                return
            if held.verb == "VS":
                passed[0] = max(passed[0], held.values[1] - sel)
                if self.bus.read("APALTCAP") is True:
                    low[0] = min(low[0], abs(held.values[0]))
            elif held.verb == "ALT":
                passed[0] = max(passed[0], held.values[0] - sel)

        started = self.until(lambda: self.bus.read("APALTCAP") is True, CAPTURE_START_S, watch)
        h = sel - self.num("ALT")
        law = abs(RATE) / 60.0 * TAU_S
        lo, hi = (f * law for f in CAPTURE_FROM)
        self.check("%s: the capture starts %.0f to %.0f ft below ALTSEL (|r| tau %.0f ft)" % (
            name, lo, hi, law), started is not None and lo <= h <= hi,
            s=started, limit_s=CAPTURE_START_S, h_ft=round(h, 1))
        if started is None:
            return False
        self.check("%s: APVERT stays VS during the capture" % name,
                   self.text("APVERT") == "VS", APVERT=self.text("APVERT"))
        worst = [0.0]

        def over():
            watch()
            worst[0] = max(worst[0], self.num("ALT") - sel)

        done = self.until(lambda: self.text("APVERT") == "ALT"
                          and self.bus.read("APALTCAP") is False, CAPTURE_DONE_S, over)
        self.bus.pilot_throttle(None)
        self.check("%s: captured: ALT at ALTSEL" % name,
                   done is not None and self.bus.read("APALTREF") == sel, s=done,
                   limit_s=CAPTURE_DONE_S, APALTREF=self.bus.read("APALTREF"), ALTSEL=sel)
        self.check("%s: the commanded rate rounds off below %d fpm" % (
            name, ROUND_OFF * RATE), low[0] < ROUND_OFF * abs(RATE), lowest_fpm=low[0],
            VSSEL=RATE)
        self.hold(OVERSHOOT_WATCH_S, over)
        self.check("%s: the target never passes ALTSEL" % name, passed[0] <= ECHO_FT,
                   past_ft=passed[0], limit_ft=ECHO_FT)
        self.check("%s: overshoot within %g ft" % (name, OVERSHOOT_FT), worst[0] <= OVERSHOOT_FT,
                   overshoot_ft=round(max(0.0, worst[0]), 1))
        self.no_mistrack(name, t0)
        return done is not None

    def alt_hold(self):
        t0 = self.bus.now()
        name = "ALT in a descent"
        sel = int(round(self.num("ALT") / 100.0) * 100 - 2 * CLIMB)
        self.set("ALTSEL", sel)
        self.set("VSSEL", -RATE)
        if self.text("APVERT") != "VS":
            self.press("VS")
            if not self.shown(name, "APVERT", "VS", t0):
                return False
        seen = self.until(lambda: abs(self.num("VS") + RATE) <= RATE_TOL, RATE_S)
        self.check("%s: VS -%d within 30%% or 200 fpm in %g s" % (name, RATE, RATE_S),
                   seen is not None, s=seen, limit_s=RATE_S, VS=self.num("VS"))
        if seen is None:
            return False
        self.hold(DESCENT_S - seen)
        alt = self.num("ALT")
        self.press("ALT")
        if not self.shown(name, "APVERT", "ALT", t0):
            return False
        ref = self.bus.read("APALTREF")
        self.check("%s: APALTREF the altitude at the press, to %d ft, not ALTSEL" % (
            name, ALT_ROUND_FT), ref is not None and ref % ALT_ROUND_FT == 0
            and abs(ref - alt) <= ALT_PRESS_FT and ref != sel,
            APALTREF=ref, ALT=round(alt, 1), ALTSEL=sel)
        self.check("%s: nothing armed, no capture" % name,
                   self.text("APVERTARM") == "" and self.bus.read("APALTCAP") is False,
                   APVERTARM=self.text("APVERTARM"), APALTCAP=self.bus.read("APALTCAP"))
        level = self.until(lambda: abs(self.num("VS")) < LEVEL_OFF_FPM, LEVEL_OFF_S)
        self.check("%s: levels off, VS under %g fpm" % (name, LEVEL_OFF_FPM), level is not None,
                   s=level, limit_s=LEVEL_OFF_S, VS=self.num("VS"))
        far = [0.0]

        def off():
            far[0] = max(far[0], abs(self.num("ALT") - ref))

        self.hold(2 * HOLD_S, off)
        self.check("%s: holds APALTREF within %g ft" % (name, ALT_HOLD_FT),
                   far[0] <= ALT_HOLD_FT, worst_ft=round(far[0], 1))
        self.no_mistrack(name, t0)
        return True

    def lvl(self):
        name = "LVL from a bank"
        self.press("DISC")
        off = self.until(lambda: self.bus.read("APENG") is False, TAKE_S)
        self.check("DISC before LVL: APENG false", off is not None, s=off)
        if off is None:
            return False
        bank = self.bus.pilot_bank(PILOT_BANK)
        if bank is None:
            self.void(name, "the pilot could not bank past %g deg (ROLL %.1f)" % (
                PILOT_BANK, self.num("ROLL")))
            self.bus.pilot_release()
            return False
        t0 = self.bus.now()
        self.press("LVL")
        took = self.until(lambda: self.bus.read("APENG") is True
                          and (self.text("APLAT"), self.text("APVERT")) == ("LVL", "LVL"), TAKE_S)
        self.bus.pilot_release()
        self.check("%s: engaged in LVL on both axes" % name, took is not None, s=took,
                   limit_s=TAKE_S, from_bank=round(bank, 1), APLAT=self.text("APLAT"),
                   APVERT=self.text("APVERT"), APMSG=self.text("APMSG"))
        if took is None:
            return False
        roll0 = abs(self.num("ROLL"))
        worst = [roll0]

        def bound():
            worst[0] = max(worst[0], abs(self.num("ROLL")))

        level = self.until(lambda: abs(self.num("ROLL")) < LVL_BANK_DEG
                           and abs(self.num("VS")) < LVL_FPM, LVL_S, bound)
        self.check("%s: level on both axes in %g s" % (name, LVL_S), level is not None,
                   s=level, limit_s=LVL_S, ROLL=self.num("ROLL"), VS=self.num("VS"))
        self.check("%s: the bank never grows past %g deg more" % (name, LVL_WORSE_DEG),
                   worst[0] <= roll0 + LVL_WORSE_DEG, at_take_deg=round(roll0, 1),
                   worst_deg=round(worst[0], 1))
        self.hold(HOLD_S, bound)
        self.check("%s: LVL stays on both axes" % name,
                   (self.text("APLAT"), self.text("APVERT")) == ("LVL", "LVL"),
                   APLAT=self.text("APLAT"), APVERT=self.text("APVERT"))
        ref = self.bus.read("APALTREF")
        self.check("%s: holds the altitude where the climb or descent stopped" % name,
                   ref is not None and abs(self.num("ALT") - ref) <= ALT_HOLD_FT,
                   APALTREF=ref, ALT=self.num("ALT"))
        self.no_mistrack(name, t0)
        return True

    def disc(self):
        self.press("DISC")
        off = self.until(lambda: self.bus.read("APENG") is False, TAKE_S)
        self.check("DISC: APENG false", off is not None, s=off, limit_s=TAKE_S)
        self.check("DISC: the pilot's, said on APDISC",
                   self.bus.read("APDISC") is True and self.text("APDISCSRC") == "PILOT",
                   APDISC=self.bus.read("APDISC"), APDISCSRC=self.text("APDISCSRC"))
        il = self.until(lambda: self.bus.read("ILENG") is False
                        and self.text("ILLAT") == "" and self.text("ILVERT") == "", TAKE_S)
        self.check("DISC: the inner loop released, no target held", il is not None, s=il,
                   ILENG=self.bus.read("ILENG"), ILLAT=self.text("ILLAT"),
                   ILVERT=self.text("ILVERT"))
        # FGCFD: the flight director stays on in the modes the autopilot had
        # (doc/flight_guidance.md section 5); FD turns it off.
        modes = (self.text("APLAT"), self.text("APVERT"), self.bus.read("FDENG"))
        self.check("DISC: the flight director stays on in LVL / LVL",
                   modes == ("LVL", "LVL", True), shown=modes)
        self.press("FD")
        fd_off = self.until(lambda: self.bus.read("FDENG") is False, TAKE_S)
        modes = (self.text("APLAT"), self.text("APVERT"), self.text("APVERTARM"),
                 self.bus.read("APALTCAP"), self.bus.read("FDENG"))
        self.check("FD off: no mode shown", fd_off is not None
                   and modes == ("", "", "", False, False), s=fd_off, shown=modes)
        clear = self.until(lambda: self.bus.read("APDISC") is False, DISC_CLEAR_S)
        self.check("DISC: the pilot's alert clears itself", clear is not None, s=clear,
                   limit_s=DISC_CLEAR_S)
        return True


def run(bus):
    """The results, one dict per check: ``name``, ``result`` (pass, fail,
    void or note), ``t`` and what was measured."""
    return Sequence(bus).run()


verdict = base.verdict
