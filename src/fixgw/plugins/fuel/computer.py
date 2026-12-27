#  SPDX-License-Identifier: GPL-2.0-or-later
"""The fuel computer's state, with no database in it (FUELC3, AER-8045).

doc/fuel_computer.md (FUELC1, ratified 2026-12-10) is the spec; the section
numbers below are its.  The plugin (``__init__.py``) feeds this class what
the bus says and writes what it returns, so every rule here is testable with
a clock the test owns.  Times are monotonic seconds; quantities are usable
gallons and gal/hr.

What it keeps:

- ``used``: FUELUSED, the integral of the total flow since the last load
  (or, for a load applied @START, since the engine run began).
- ``load``: the fuel load the pilot set, None until one is set.
- ``status``: FUELSTAT, the SET, RESTORED and GAP bits.
- ``run_burn`` and ``run_gap``: R, the burn since the previous engine run
  ended, and whether a gap fell inside it (section 2).
- ``running``: whether an engine run is in progress; None until a fresh
  tach reading decides it.
- ``ran``: an engine run has been in progress since this process started.
  With no load set it is FUELNOLOAD, CAS's FUEL LOAD NOT SET (FUELMM7,
  fix-gateway#589).
- ``odometer``: every gallon this process has integrated, never reset.  A
  follower uses it to carry the leader's relayed state forward (section 2).
- ``disagreeing``: FUELDISAG, FUELDIFF beyond the installer's magnitude
  for the installer's time (FUELMM4, fix-gateway#586).
- ``basis``: the fuel per nm the projections use, and FUELEST
  (:mod:`fixgw.plugins.fuel.basis`, FUELRING2).
"""

import math

from fixgw import command_line
from fixgw.plugins.fuel.basis import NO_BASIS, Basis

SET = 0x01
RESTORED = 0x02
GAP = 0x04

#: Verbs that state an absolute load, and so start a new one (section 3).
ABSOLUTE = ("FULL", "TABS", "SET", "TANKS")
#: Verbs that take the @START modifier: the absolute loads whose value does
#: not come from the sensors now.
AT_START = ("FULL", "TABS", "SET")
#: How many arguments each verb consumes.  Any other token is refused PARSE.
ARGS = {"FULL": 0, "TABS": 0, "SET": 1, "ADD": 1, "TANKS": 0, "SAME": 0}
MODIFIER = "@START"

#: The bound on a load when no tank capacity is configured: FUELREM's range.
KEY_MAX_GAL = 999.9
#: FUELRNG's range.
RANGE_MAX_NM = 9999.9

#: The keys a follower copies from the leader (section 2).
RELAYED = ("FUELUSED", "FUELREM", "FUELSTAT")

#: A relayed copy older than the old leader's last vote by more than this
#: means the state link was down while the leader was still alive.
RELAY_STALE_S = 2.0


class Refused(Exception):
    """A command refused; ``reason`` goes to FUELMSG (32 characters at most)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _no_log(_msg):
    pass


class Computer:
    def __init__(self, start_rpm=500.0, tol_s=2.0, stop_s=10.0, tabs_gal=None, log=None,
                 warn=None, disagree_gal=None, disagree_s=0.0, basis=None):
        self.start_rpm = float(start_rpm)
        self.tol_s = float(tol_s)
        self.stop_s = float(stop_s)
        self.tabs_gal = None if tabs_gal is None else float(tabs_gal)
        # FUELMM4: None is off, as shipped.
        self.disagree_gal = None if disagree_gal is None else float(disagree_gal)
        self.disagree_s = float(disagree_s)
        self.log = log or _no_log
        self.warn = warn or _no_log
        self.basis = basis or Basis()

        self.used = 0.0
        self.load = None
        self.status = 0
        self.run_burn = 0.0
        self.run_gap = False
        self.running = None
        self.ran = False
        self.odometer = 0.0
        self.last_flow = 0.0

        self._last = None            # (t, total, fresh): the last flow sample
        self._last_fresh_t = None
        self._gap_from = None        # the last fresh sample before a gap in progress
        self._stopped_since = None   # every engine fresh and below start_rpm since then
        # What a state file said about the run, held until the first fresh
        # tach reading says whether that run is still going (section 2).
        self._restored_run = None
        # A restored state waits for the first fresh flow sample: flow then
        # means fuel burned while the gateway was down (section 2).
        self._first_flow_pending = False
        # The leader's relayed keys: key -> (value, arrival t, odometer
        # then, gaps then).
        self._relay = {}
        self._gaps = 0               # gaps this process has seen, for the relay
        self.disagreeing = False
        self._disagree_edge = None   # since when FUELDIFF has read the other way

    # ------------------------------------------------------------------
    # Integration (section 2)
    # ------------------------------------------------------------------
    def flow(self, now, total, fresh):
        """One flow sample: the total flow, written at ``now``.  ``fresh`` is
        False when any engine's flow is old, bad, failed, unwritten, or older
        than its tol.  A step is integrated only when both ends are fresh and
        no more than tol apart; a longer silence is never bridged."""
        self.check_gap(now)
        last = self._last
        if fresh and last is not None and last[2] and 0.0 <= now - last[0] <= self.tol_s:
            burn = (last[1] + total) / 2.0 * (now - last[0]) / 3600.0
            self.used += burn
            self.run_burn += burn
            self.odometer += burn
        if fresh:
            if self._gap_from is not None:
                self.warn("fuel: flow back after %.1f s without it; FUELUSED does not include "
                         "that time (GAP)" % (now - self._gap_from))
                self._gap_from = None
            if self._first_flow_pending:
                self._first_flow_pending = False
                if total > 0.0:
                    self.status |= GAP
                    self.warn("fuel: the engine was running when the gateway started; the fuel "
                             "burned while it was down is unknown (GAP)")
            self._last_fresh_t = now
            self.last_flow = total
        self._last = (now, total, fresh)

    def check_gap(self, now):
        """Set GAP once the flow has been missing for longer than its tol.
        The plugin calls this on its own clock, so a source that goes quiet
        is noticed without waiting for its next write."""
        if (self._gap_from is None and self._last_fresh_t is not None
                and now - self._last_fresh_t > self.tol_s):
            self._gap_from = self._last_fresh_t
            self._gaps += 1
            self.status |= GAP
            self.run_gap = True
            self.warn("fuel: no fresh fuel flow for more than %.1f s: GAP set, and the gap is "
                     "not counted" % self.tol_s)

    # ------------------------------------------------------------------
    # The engine run (section 2)
    # ------------------------------------------------------------------
    def tach(self, now, readings):
        """``readings``: one (rpm, fresh) per configured engine.  Only a
        fresh reading begins or ends a run; a non-fresh one holds the state,
        and restarts the 10 s a stop has to last."""
        above = any(fresh and rpm > self.start_rpm for rpm, fresh in readings)
        all_below = bool(readings) and all(fresh and rpm < self.start_rpm
                                           for rpm, fresh in readings)
        if self.running is None:
            if above:
                self._decide(True)
            elif all_below:
                self._decide(False)
            return
        if above:
            self._stopped_since = None
            if not self.running:
                self.running = True
                self.ran = True
                self.log("fuel: engine run began; R holds %.2f gal since the last run" %
                         self.run_burn)
        elif all_below:
            if not self.running:
                return
            if self._stopped_since is None:
                self._stopped_since = now
            elif now - self._stopped_since >= self.stop_s:
                self.log("fuel: engine run ended (every engine below %g RPM for %g s); R was "
                         "%.2f gal" % (self.start_rpm, self.stop_s, self.run_burn))
                self.running = False
                self.basis.reset()
                self.run_burn = 0.0
                self.run_gap = False
                self._stopped_since = None
        else:
            self._stopped_since = None

    def _decide(self, running):
        """The first fresh tach reading after boot decides the run.  Running:
        the stored R carries on and the run gap is set, since the burn while
        the gateway was down is unknown.  Stopped: the previous run has
        ended, and R is only what this process has seen since boot."""
        stored = self._restored_run
        self._restored_run = None
        if running:
            if stored is not None:
                self.run_burn += stored[0]
            self.run_gap = True
            self.log("fuel: an engine was running at the first tach reading; R carries on, "
                     "with the run gap set")
            self.ran = True
        self.running = running

    def start_refusal(self, tachs):
        """Why @START cannot apply now, or None.  ``tachs``: one (written,
        fresh) per configured engine."""
        if not tachs or not any(written for written, _ in tachs):
            return "NO TACH"
        if not all(fresh for _, fresh in tachs):
            return "TACH INVALID"
        if self.running is None:
            return "RUN UNKNOWN"
        return None

    # ------------------------------------------------------------------
    # Commands (section 3)
    # ------------------------------------------------------------------
    def command(self, line, capacity=None, tanks=None, tachs=()):
        """Apply one FUELCMD line.  ``capacity``: the sum of FUELQn.Max, or
        None when a tank's Max is unset.  ``tanks``: FUELQT when it is
        fresh, else None.  ``tachs``: as for start_refusal.

        Returns (ack, msg, entry): ack is seq or -seq (-1 for a line whose
        seq does not parse), msg is FUELMSG, and entry is the calibration log
        record for a new load, or None."""
        try:
            seq, verb, args = command_line.parse(line)
        except command_line.Refused:
            return -1, "PARSE", None
        try:
            msg, entry = self._dispatch(verb, list(args), capacity, tanks, tachs)
        except Refused as r:
            return -seq, r.reason, None
        return seq, msg, entry

    def _dispatch(self, verb, args, capacity, tanks, tachs):
        if verb not in ARGS:
            raise Refused("UNKNOWN VERB")
        start = bool(args) and args[-1].upper() == MODIFIER
        if start:
            args = args[:-1]
        if len(args) != ARGS[verb] or (start and verb not in AT_START):
            raise Refused("PARSE")
        gal = None
        if args:
            try:
                gal = float(args[0])
            except ValueError:
                raise Refused("PARSE")
            if not math.isfinite(gal):
                raise Refused("PARSE")
        bound = KEY_MAX_GAL if capacity is None else capacity

        if verb == "SAME":
            if self.load is None:
                raise Refused("NO LOAD")
            self.status &= ~(RESTORED | GAP)
            return "CONFIRMED", None
        if verb == "ADD":
            if self.load is None:
                raise Refused("NO LOAD")
            if self.status & RESTORED:
                raise Refused("RESTORED: SAME OR NEW LOAD")
            if gal <= 0.0:
                raise Refused("RANGE")
            if self.load - self.used + gal > bound:
                raise Refused("OVER CAPACITY")
            self.load += gal
            return "ADD %.1f" % gal, self._entry(verb, False, self.used, True)

        if verb == "FULL":
            if capacity is None:
                raise Refused("TANK MAX UNSET")
            load = capacity
        elif verb == "TABS":
            if self.tabs_gal is None:
                raise Refused("TABS NOT CONFIGURED")
            load = self.tabs_gal
        elif verb == "SET":
            if gal < 0.0 or gal > bound:
                raise Refused("RANGE")
            load = gal
        else:  # TANKS
            if tanks is None:
                raise Refused("TANKS INVALID")
            load = float(tanks)
        return self._new_load(verb, load, start, tachs)

    def _new_load(self, verb, load, start, tachs):
        if start:
            why = self.start_refusal(tachs)
            if why:
                raise Refused(why)
            if self.run_burn > load:
                raise Refused("BURN > LOAD")
            # The fill came before the run, so the log gets the burn up to
            # the run's start.  Negative: an earlier load fell inside this
            # run, and the entry says it is no use for calibration.
            before = self.used - self.run_burn
            entry = self._entry(verb, True, before, before >= 0.0, load)
            self.used = self.run_burn
            # A gap since the run began is still burn missing from R.
            self.status = SET | (GAP if self.run_gap else 0)
            msg = "%s %.1f @START" % (verb, load)
        else:
            entry = self._entry(verb, False, self.used, True, load)
            self.used = 0.0
            self.status = SET
            msg = "%s %.1f" % (verb, load)
        self.load = load
        return msg, entry

    def _entry(self, verb, start, used, usable, load=None):
        return {"verb": verb, "start": start, "used": round(used, 3),
                "load": round(self.load if load is None else load, 3), "usable": usable}

    # ------------------------------------------------------------------
    # Outputs
    # ------------------------------------------------------------------
    def remaining(self):
        """(FUELREM, bad, fail)."""
        if self.load is None:
            return 0.0, False, True
        return max(0.0, self.load - self.used), bool(self.status & (RESTORED | GAP)), False

    def outputs(self, flow, tanks, gs=None, dest=None, tas=None):
        """Every output key's (value, old, bad, fail).  ``flow``: FUELFT's
        (total, old, bad, fail).  ``tanks``: FUELQT's (value, old, bad, fail,
        written).  ``gs`` and ``tas``: GS's and TAS's (value, old, bad, fail,
        written), None when not in the database; only a PLANNED basis reads
        them.  ``dest``: FPLDESTDIS's (value, old, bad, fail, written, plan),
        where ``plan`` is False with no active plan or in VECTORS (section
        6); None when it is not in the database."""
        total, f_old, f_bad, f_fail = flow
        rem, r_bad, r_fail = self.remaining()
        if r_fail or f_fail or total <= 0.0:
            endur = 0
        else:
            endur = int(min(86400.0, rem / total * 3600.0))
        e_bad, e_fail = r_bad or f_bad or total <= 0.0, r_fail or f_fail
        q_val, q_old, q_bad, q_fail, q_written = tanks
        # Stage 2 (FUELRING2): fuel per nm from the basis FUELEST names,
        # never this instant's FUELFT / GS.  NO BASIS fails both.
        est, per_nm, b_old, b_bad = self.basis.current(gs, tas)
        old, bad = f_old or b_old, r_bad or f_bad or b_bad
        rng_fail = r_fail or f_fail or est == NO_BASIS
        rng = 0.0 if rng_fail else min(RANGE_MAX_NM, rem / per_nm)
        # FUELDEST: fail with no plan or in VECTORS, where the engine's 0 is
        # not a distance to the destination.
        d_val, d_old, d_bad, d_fail, d_written, plan = dest or (0.0, False, False, True, False, False)
        dest_fail = rng_fail or d_fail or not d_written or not plan
        fuel_dest = 0.0 if dest_fail else rem - per_nm * d_val
        return {
            "FUELFT": (total, f_old, f_bad, f_fail),
            "FUELUSED": (self.used, False, False, False),
            "FUELREM": (rem, False, r_bad, r_fail),
            # FUELREM's flags, and FUELFT's: an endurance is only as good as
            # the flow it divides by.  Bad while the flow is 0.
            "ENDUR": (endur, f_old, e_bad, e_fail),
            "FUELDIFF": (rem - q_val, q_old, r_bad or q_bad,
                         r_fail or q_fail or not q_written),
            "FUELSTAT": (self.status, False, False, False),
            # FUELMM7: no load set once an engine run has begun.  The run
            # is this computer's own (section 2), so CAS does not judge it.
            "FUELNOLOAD": (self.ran and not self.status & SET, False, False, False),
            "FUELEST": (est, False, False, False),
            # FUELREM's flags and FUELFT's, and on a PLANNED basis GS's and
            # TAS's.
            "FUELRNG": (rng, old, bad, rng_fail),
            "FUELDEST": (fuel_dest, old or d_old, bad or d_bad, dest_fail),
        }

    # ------------------------------------------------------------------
    # The disagreement with the tanks (FUELMM4, fix-gateway#586)
    # ------------------------------------------------------------------
    def disagree(self, now, diff):
        """FUELDISAG's (value, old, bad, fail).  ``diff``: FUELDIFF's
        (value, old, bad, fail).  It goes true once FUELDIFF, either way,
        has stayed beyond disagree_gal for disagree_s, and false once it has
        stayed within it as long, so a sender sloshing in turbulence or
        reading off in a climb neither raises it nor flaps it.  An invalid
        FUELDIFF clears it at once and carries its flags: neither number is
        then a disagreement.  Fail while off (no disagree_gal)."""
        value, old, bad, fail = diff
        if self.disagree_gal is None or old or bad or fail:
            self.disagreeing = False
            self._disagree_edge = None
            return False, old, bad, fail or self.disagree_gal is None
        if (abs(value) > self.disagree_gal) == self.disagreeing:
            self._disagree_edge = None
        elif self._disagree_edge is None:
            self._disagree_edge = now
        if self._disagree_edge is not None and now - self._disagree_edge >= self.disagree_s:
            self.disagreeing = not self.disagreeing
            self._disagree_edge = None
        return self.disagreeing, False, False, False

    def load_over_tanks(self, diff):
        """Whether a load just set reads above the tanks by more than
        disagree_gal: FUELDIFF, both inputs valid, read right after the
        ack.  Never refuses or changes the load (frozen decision (c))."""
        value, old, bad, fail = diff
        return (self.disagree_gal is not None and not (old or bad or fail)
                and value > self.disagree_gal)

    # ------------------------------------------------------------------
    # Persistence (section 2)
    # ------------------------------------------------------------------
    def to_dict(self, wall_time):
        run_burn, run_gap, running = self.run_burn, self.run_gap, self.running
        if self._restored_run is not None:
            # Undecided: what the file said still stands.
            run_burn += self._restored_run[0]
            run_gap = run_gap or self._restored_run[1]
            running = self._restored_run[2]
        return {"used": self.used, "load": self.load, "status": self.status,
                "run_burn": run_burn, "run_gap": run_gap, "running": running,
                "wall_time": wall_time, "last_flow": self.last_flow}

    def restore(self, data):
        """Carry a state file into this process.  FUELREM goes bad
        (RESTORED) until the pilot confirms it; the run waits for the first
        fresh tach reading.  Raises KeyError, TypeError or ValueError for a
        file that is not a fuel state."""
        used = float(data["used"])
        load = data["load"]
        load = None if load is None else float(load)
        status = int(data["status"]) & (SET | RESTORED | GAP)
        run = (float(data["run_burn"]), bool(data["run_gap"]), data["running"])
        self.used, self.load = used, load
        self.status = status | RESTORED
        if load is not None:
            self.status |= SET
        self._restored_run = run
        self._first_flow_pending = True

    # ------------------------------------------------------------------
    # Redundant nodes (section 2)
    # ------------------------------------------------------------------
    def relayed(self, key, value, now):
        """A follower's copy of one of the leader's keys, as it arrived."""
        self._relay[key] = (value, now, self.odometer, self._gaps)

    def relay_time(self):
        """When the copy was taken: the oldest of its arrivals, since netfix
        sends each key on its own.  None with no copy."""
        need = RELAYED if self._relay_has_load() else ("FUELUSED", "FUELSTAT")
        if not all(k in self._relay for k in need):
            return None
        return min(self._relay[k][1] for k in need)

    def _relay_has_load(self):
        stat = self._relay.get("FUELSTAT")
        return stat is not None and int(stat[0]) & SET

    def take_over(self, leader_vote_t):
        """Become the leader: resume from the relayed copy, carried forward
        by this node's own burn since it arrived.  ``leader_vote_t``: when
        the old leader's last vote arrived, or None.

        Returns why the copy is in doubt (and RESTORED set), or None."""
        relay = self._relay
        copied = self.relay_time()
        if copied is None:
            why = "NO RELAYED STATE"
            if "FUELSTAT" in relay and "FUELUSED" in relay:
                why = "NO RELAYED FUELREM"   # the leader's FUELREM was flagged
        else:
            used_v, _, used_odo, used_gaps = relay["FUELUSED"]
            self.used = float(used_v) + (self.odometer - used_odo)
            self.status = int(relay["FUELSTAT"][0]) & (SET | RESTORED | GAP)
            if self._gaps != used_gaps or self._gap_from is not None:
                # This node's own burn since the copy missed a gap.
                self.status |= GAP
            if self._relay_has_load():
                rem_v, _, rem_odo, _ = relay["FUELREM"]
                # Both relayed values carried to one instant by this node's
                # own burn: REM + USED is then the load.
                self.load = float(rem_v) + float(used_v) + (rem_odo - used_odo)
            else:
                self.load = None
            why = None
            if leader_vote_t is not None and leader_vote_t - copied > RELAY_STALE_S:
                why = "RELAY STALE"
            elif self.status & RESTORED:
                why = "LEADER WAS RESTORED"
        if why:
            self.status |= RESTORED
        return why
