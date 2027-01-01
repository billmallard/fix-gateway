#  SPDX-License-Identifier: GPL-2.0-or-later
"""The fuel computer: fixgw.plugins.fuel (FUELC3, AER-8045).

Fuel used, remaining and endurance from the fuel flow already on the bus.
The spec is doc/fuel_computer.md (FUELC1, ratified by Bill on AER-7686,
2026-12-10); the keys are FUELC2's (database/fuel.yaml, doc/fuel_keys.md);
how to run it is doc/plugins/fuel.md.  The rules live in
:mod:`fixgw.plugins.fuel.computer`, which holds no database; this module
feeds it what the bus says and writes what it returns.

It reads FUELF1..FUELFe, TACH1..TACHe, FUELQ1..FUELQt's Max aux, FUELQT,
FUELCMD, the QVOTEn votes, GS, TAS, VS, TRACK, the flight plan engine's
FPLDESTDIS, FPLSTATE and FPLPHASE, and on a follower the leader's relayed
FUELUSED, FUELREM and FUELSTAT.  It writes FUELFT, FUELUSED, FUELREM, ENDUR,
FUELDIFF, FUELSTAT, FUELEST, FUELRNG, FUELDEST (stage 2, FUELC6 and
FUELRING2), FUELCMDACK and FUELMSG, FUELMM4's FUELDISAG and FUELLOADHI,
and FUELMM7's FUELNOLOAD, only on the quorum leader.  It never
writes a tank key or FUELREMX.

Config (``connections/fuel.yaml``)::

    fuel:
      load: FUEL
      module: fixgw.plugins.fuel
      state_file: "{CONFIG}/fuel_state.json"   # optional; default shown
      log_file: "{CONFIG}/fuel_log.jsonl"      # optional; default shown
      start_rpm: 500         # between cranking and idle; marks the engine run
      tabs_gal: 30.0         # optional; TABS is refused without it
      cruise_ff_gph: 16.7    # optional, no default: the planned cruise flow
      cruise_tas_kt: 159     # optional, no default: the planned cruise TAS
      disagree_gal: 3.0      # optional; FUELDISAG and FUELLOADHI are off without it
      disagree_s: 120        # needed with disagree_gal

With both cruise numbers set, FUELDEST and FUELRNG are PLANNED before the
flight first settles; without them they fail until it does (FUELRING1 D2).
"""

import datetime
import json
import math
import os
import threading
import time

import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.quorum as quorum
from fixgw import statefile
from fixgw.plugins.fuel.basis import Basis
from fixgw.plugins.fuel.computer import RELAYED, Computer
from fixgw.request_channel import RequestChannel

#: The leader writes its outputs on this tick even when nothing changed, so
#: a follower's relayed copy does not age while the engine is stopped.
TICK_S = 1.0
#: While fuel flows, the state file is rewritten this often: a power cut
#: then loses at most this much burn (section 2; 0.03 gal at 10 gal/hr).
PERSIST_S = 10.0
#: Every engine below start_rpm for this long ends the run (section 2).
RUN_STOP_S = 10.0
FUELMSG_LEN = 32
#: FUELLOADHI stays true at least this long, then the tick clears it: CAS
#: latches its line until acknowledged (FUELMM4).
LOAD_HI_S = 1.0


def _flags_ok(value):
    # (value, annunciate, old, bad, fail, secfail)
    return not (value[2] or value[3] or value[4])


class Plugin(plugin.PluginBase):
    join_timeout = 2.0

    def __init__(self, name, config, config_meta, clock=time.monotonic, wall=time.time):
        super().__init__(name, config, config_meta)
        self.clock = clock
        self.wall = wall
        config_dir = config.get("CONFIGPATH", ".")
        # "{CONFIG}" expands to the config directory, as for flightplan.
        self.state_file = config.get("state_file", "{CONFIG}/fuel_state.json").format(
            CONFIG=config_dir)
        self.log_file = config.get("log_file", "{CONFIG}/fuel_log.jsonl").format(
            CONFIG=config_dir)
        self.tick_s = float(config.get("tick_s", TICK_S))
        self.persist_s = float(config.get("persist_s", PERSIST_S))
        self.computer = None
        self.lock = threading.RLock()
        self.channel = None
        self.callbacks = []
        self.role = None             # True leader, False follower; None before the first tick
        self.last_persist = None
        self.relay_stamps = {}       # key -> item timestamp of the last relayed write taken
        self.flow_stamps = {}
        self.vote_stamps = {}
        self.vote_arrivals = {}      # node id -> clock time its last vote arrived
        self.old_leader = None       # the node a follower last saw leading
        self.load_hi_at = None       # when FUELLOADHI went true

    # ---- start and stop -------------------------------------------------
    def run(self):
        e = database.variables.get("e") or 1
        t = database.variables.get("t") or 0
        self.flow_keys = [f"FUELF{n}" for n in range(1, e + 1)]
        self.tach_keys = [f"TACH{n}" for n in range(1, e + 1)]
        self.tank_keys = [f"FUELQ{n}" for n in range(1, t + 1)]
        self.vote_keys = {n: f"QVOTE{n}" for n in range(1, (database.variables.get("n") or 0) + 1)}
        tol_s = self.db_get_item("FUELF1").tol / 1000.0
        disagree_gal, disagree_s = self._disagree_config()
        self.computer = Computer(
            start_rpm=self.config.get("start_rpm", 500),
            tol_s=tol_s,
            stop_s=float(self.config.get("run_stop_s", RUN_STOP_S)),
            tabs_gal=self.config.get("tabs_gal"),
            log=self.log.info,
            warn=self.log.warning,
            disagree_gal=disagree_gal,
            disagree_s=disagree_s,
            basis=self._basis(),
        )
        self._restore()
        for key in self.flow_keys:
            self._listen(key, self._on_flow)
        for key in self.tach_keys:
            self._listen(key, self._on_tach)
        for key in RELAYED:
            self._listen(key, self._on_relay)
        for key in self.vote_keys.values():
            self._listen(key, self._on_vote)
        # A flag change on FUELCMD is not a second command (CMDREPLAY1).
        self.channel = RequestChannel(self)
        self.channel.listen("FUELCMD", self._on_command)
        if self._is_leader():
            self._publish()
        super().run()    # the worker: loop_body(), once a tick

    def _basis(self):
        """The cruise numbers (FUELRING1 D2): both, positive, or neither."""
        ff, tas = self.config.get("cruise_ff_gph"), self.config.get("cruise_tas_kt")
        try:
            ff = None if ff is None else float(ff)
            tas = None if tas is None else float(tas)
        except (TypeError, ValueError):
            ff = tas = -1.0
        if (ff is None) != (tas is None) or (ff is not None and (ff <= 0.0 or tas <= 0.0)):
            self.log.error("fuel: cruise_ff_gph and cruise_tas_kt must both be set and positive; "
                           "no planned basis")
            ff = tas = None
        return Basis(cruise_ff_gph=ff, cruise_tas_kt=tas)

    def stop(self):
        try:
            super().stop()
        finally:
            if self.channel is not None:
                self.channel.close()
            for key, func in self.callbacks:
                self.db_callback_del(key, func)
            self.callbacks = []
            if self.computer is not None:
                self._persist()

    def get_status(self):
        c = self.computer
        if c is None:
            return {}
        return {"Load": "none" if c.load is None else "%.1f gal" % c.load,
                "Used": "%.2f gal" % c.used, "Status": c.status,
                "Run": {None: "undecided", True: "running", False: "stopped"}[c.running],
                "Run burn": "%.2f gal" % c.run_burn,
                "Role": {None: "-", True: "leader", False: "follower"}[self.role]}

    def _disagree_config(self):
        """(disagree_gal, disagree_s), or (None, 0) for off: as shipped, and
        for a magnitude or time that is missing or not a positive number,
        which is logged.  The two numbers are the installer's (FUELMM4)."""
        gal, secs = self.config.get("disagree_gal"), self.config.get("disagree_s")
        if gal is None and secs is None:
            return None, 0.0
        try:
            gal, secs = float(gal), float(secs)
        except (TypeError, ValueError):
            gal = secs = None
        if gal is None or not (gal > 0.0 and secs > 0.0) or not math.isfinite(gal + secs):
            self.log.error("fuel: disagree_gal and disagree_s must both be set, a positive "
                           "number of gallons and seconds: FUEL DISAGREE and FUEL LOAD > "
                           "TANKS are off")
            return None, 0.0
        return gal, secs

    def _listen(self, key, func):
        self.db_callback_add(key, func)
        self.callbacks.append((key, func))

    # ---- the clock ------------------------------------------------------
    def loop_body(self):
        if self.stopping.wait(self.tick_s):
            return
        try:
            self.tick()
        except Exception as e:
            self.log.error("fuel: tick failed: %s" % e)

    def tick(self):
        """Once a second: notice a silent flow, follow the engine run, take
        over on becoming the leader, publish, and persist while fuel flows."""
        now = self.clock()
        leader = self._is_leader()
        with self.lock:
            self.computer.check_gap(now)
            self.computer.tach(now, self._tach_readings())
            # Every node keeps its own basis, so a new leader has one.
            self.computer.basis.sample(now, self._fresh_flow(), self._fresh("GS"),
                                       self._fresh("VS"), self._fresh("TRACK"))
            took_over = None
            if leader and self.role is False:
                why = self.computer.take_over(self.vote_arrivals.get(self.old_leader))
                took_over = why or "TOOK OVER"
            elif not leader:
                self._note_leader()
            self.role = leader
        if took_over:
            self.log.warning("fuel: this node is now the leader: %s" % took_over)
            self.db_write("FUELMSG", took_over[:FUELMSG_LEN])
            self._persist()
        if self.load_hi_at is not None and now - self.load_hi_at >= LOAD_HI_S:
            self.load_hi_at = None
            self.db_write("FUELLOADHI", False)
        if leader:
            self._publish()
        if (self.computer.last_flow > 0.0 and
                (self.last_persist is None or now - self.last_persist >= self.persist_s)):
            self._persist()

    # ---- quorum ---------------------------------------------------------
    def _is_leader(self):
        """The same rule as compute's require_leader, and not before the
        quorum plugin has voted once: until then quorum.leader is True on
        every node (plugins/quorum), and a follower would publish."""
        if not quorum.enabled:
            return True
        try:
            settled = self.db_get_item("LEADER").written
        except KeyError:
            settled = True
        return bool(quorum.leader and settled)

    def _on_vote(self, key, value, udata=None):
        item = self.db_get_item(key)
        if self.vote_stamps.get(key) == item.timestamp or not isinstance(value, tuple):
            return
        self.vote_stamps[key] = item.timestamp
        if _flags_ok(value):
            self.vote_arrivals[int(key[len("QVOTE"):])] = self.clock()

    def _note_leader(self):
        """A follower remembers who leads: the highest fresh vote not its own."""
        votes = []
        for n, key in self.vote_keys.items():
            if n == quorum.nodeid:
                continue
            v = self.db_read(key)
            if _flags_ok(v) and self.db_get_item(key).written:
                votes.append((v[0], n))
        if votes:
            self.old_leader = max(votes)[1]

    def _on_relay(self, key, value, udata=None):
        """A follower's copy of the leader's state.  The sending netfix drops
        a flagged value, and the receiving one writes the bare value (``@w``),
        so the flags here are whatever this node last wrote when it led:
        every write is a relay, whatever its flags."""
        if self._is_leader() or not isinstance(value, tuple):
            return
        item = self.db_get_item(key)
        if self.relay_stamps.get(key) == item.timestamp:
            return
        self.relay_stamps[key] = item.timestamp
        with self.lock:
            self.computer.relayed(key, value[0], self.clock())

    # ---- inputs ---------------------------------------------------------
    def _on_flow(self, key, value, udata=None):
        item = self.db_get_item(key)
        if self.flow_stamps.get(key) == item.timestamp:
            return   # a flag change or an expiry: not a sample
        self.flow_stamps[key] = item.timestamp
        total, old, bad, fail = self._flow()
        with self.lock:
            self.computer.flow(self.clock(), total, not (old or bad or fail))
        if self._is_leader():
            self.db_get_item("FUELFT").set(total, old=old, bad=bad, fail=fail)

    def _flow(self):
        """FUELFT: the sum of every engine's flow, failed while any engine's
        flow has never been written (section 4: the stock sum leaves it out
        and reads high)."""
        total, old, bad, fail = 0.0, False, False, False
        for key in self.flow_keys:
            v = self.db_read(key)
            total += v[0]
            old, bad, fail = old or v[2], bad or v[3], fail or v[4]
            if not self.db_get_item(key).written:
                fail = True
        return total, old, bad, fail

    def _fresh_flow(self):
        total, old, bad, fail = self._flow()
        return total, not (old or bad or fail)

    def _fresh(self, key):
        """(value, fresh) for the basis; not fresh when absent."""
        try:
            v = self.db_read(key)
            return v[0], _flags_ok(v) and self.db_get_item(key).written
        except KeyError:
            return 0.0, False

    def _on_tach(self, key, value, udata=None):
        with self.lock:
            self.computer.tach(self.clock(), self._tach_readings())

    def _tach_readings(self):
        out = []
        for key in self.tach_keys:
            v = self.db_read(key)
            out.append((v[0], _flags_ok(v) and self.db_get_item(key).written))
        return out

    def _tach_status(self):
        return [(self.db_get_item(key).written, fresh)
                for key, (_, fresh) in zip(self.tach_keys, self._tach_readings())]

    def _capacity(self):
        """FULL: the sum of FUELQn.Max, usable capacity (FUEL1 D2); None when
        any tank's Max is unset."""
        total = 0.0
        for key in self.tank_keys:
            m = self.db_get_item(key).get_aux_value("Max")
            if m is None:
                return None
            total += m
        return total if self.tank_keys else None

    def _tanks(self):
        v = self.db_read("FUELQT")
        return v[0] if _flags_ok(v) and self.db_get_item("FUELQT").written else None

    # ---- commands -------------------------------------------------------
    def _on_command(self, line):
        """Only the leader acts on FUELCMD, and only it acks (section 2)."""
        if not self._is_leader():
            return
        with self.lock:
            ack, msg, entry = self.computer.command(
                line, capacity=self._capacity(), tanks=self._tanks(), tachs=self._tach_status())
        if entry is not None:
            self._log_load(entry)
        # FUELMSG first: the panel reads the reason when the ack changes.
        self.db_write("FUELMSG", msg[:FUELMSG_LEN])
        self.db_write("FUELCMDACK", ack)
        if ack < 0:
            self.log.info("fuel: refused %r: %s" % (line, msg))
            return
        self._persist()
        diff = self._publish()["FUELDIFF"]
        if entry is not None and self.computer.load_over_tanks(diff):
            # Held one tick, and CAS latches it until acknowledged (FUELMM4).
            self.log.warning("fuel: the load set reads %.1f gal above the tanks" % diff[0])
            self.load_hi_at = self.clock()
            self.db_write("FUELLOADHI", True)

    def _log_load(self, entry):
        """The calibration log (section 4): one line per fuel load."""
        record = dict(entry, time=datetime.datetime.fromtimestamp(
            self.wall(), datetime.timezone.utc).isoformat(timespec="seconds"))
        try:
            with open(self.log_file, "a") as f:
                f.write(json.dumps(record) + "\n")
        except OSError as e:
            self.log.error("fuel: could not append to %s: %s" % (self.log_file, e))

    # ---- outputs --------------------------------------------------------
    def _publish(self):
        q = self.db_read("FUELQT")
        tanks = (q[0], q[2], q[3], q[4], self.db_get_item("FUELQT").written)
        with self.lock:
            out = self.computer.outputs(self._flow(), tanks, self._gs(), self._dest(), self._tas())
            out["FUELDISAG"] = self.computer.disagree(self.clock(), out["FUELDIFF"])
        for key, (value, old, bad, fail) in out.items():
            self.db_get_item(key).set(value, old=old, bad=bad, fail=fail)  # writes: FUELFT, FUELUSED, FUELREM, ENDUR, FUELDIFF, FUELSTAT, FUELNOLOAD, FUELEST, FUELRNG, FUELDEST, FUELDISAG
        return out

    def _gs(self):
        """GS for a PLANNED basis, or None with no GS in the database."""
        try:
            v = self.db_read("GS")
            return (v[0], v[2], v[3], v[4], self.db_get_item("GS").written)
        except KeyError:
            return None

    def _tas(self):
        """TAS for a PLANNED basis's wind component, or None with no TAS in
        the database."""
        try:
            v = self.db_read("TAS")
            return (v[0], v[2], v[3], v[4], self.db_get_item("TAS").written)
        except KeyError:
            return None

    def _dest(self):
        """FPLDESTDIS for FUELDEST, and whether a plan is active and not in
        VECTORS (section 6): there the engine writes 0, which is not a
        distance to the destination.  None with no FPLDESTDIS in the
        database (one edited before FUELC5)."""
        try:
            v = self.db_read("FPLDESTDIS")
            written = self.db_get_item("FPLDESTDIS").written
            plan = self.db_read("FPLSTATE")[0] != 0 and self.db_read("FPLPHASE")[0] != "VECTORS"
        except KeyError:
            return None
        return (v[0], v[2], v[3], v[4], written, plan)

    # ---- persistence ----------------------------------------------------
    def _restore(self):
        """At start, before the first sample: the stored state comes back
        RESTORED, so FUELREM reads bad until the pilot confirms it (D3)."""
        try:
            data = statefile.read(self.state_file)
        except (OSError, ValueError) as e:
            self.log.warning("fuel: could not read %s (%s): starting with no fuel load"
                             % (self.state_file, e))
            return
        if data is None:
            return
        try:
            self.computer.restore(data)
        except (KeyError, TypeError, ValueError) as e:
            self.log.warning("fuel: %s is not a fuel state (%s): starting with no fuel load"
                             % (self.state_file, e))
            return
        self.log.warning("fuel: restored the fuel state from %s; FUELREM reads bad until the "
                         "pilot confirms it (SAME) or sets a new load" % self.state_file)

    def _persist(self):
        with self.lock:
            data = self.computer.to_dict(self.wall())
            self.last_persist = self.clock()
            try:
                statefile.write(self.state_file, data)
            except (OSError, TypeError) as e:
                self.log.error("fuel: could not write %s: %s" % (self.state_file, e))
