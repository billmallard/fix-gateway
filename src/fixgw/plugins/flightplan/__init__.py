#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The flightplan navigation engine plugin (FP2, fix-gateway#23).
#
"""The flight-plan navigation engine: fixgw.plugins.flightplan.

A compute-only plugin -- it never needs a nav database, only coordinates.
It reads the route block (``FPL1..100``, ``FPLCOUNT``, the segment table
``FPLS1..100``/``FPLSEGCNT`` (RS1), the ``FPLAPRTYPE``/``FPLDBCYC``
provenance, on ``FPLSEQ`` change), ``DTO*``, ``FPLCMD``,
``LAT``/``LONG``/``GS``/``MAGVAR``,
and writes the engine output keys defined by FP1 (``doc/flightplan_keys.md``):
leg guidance (DTK/XTK/CDI/TO-FROM), sequencing, Direct-To, SUSP/RESUME, the
full DO-229 CDI-scaling/flight-phase behaviour including the approach
(Bill's ruling of 2026-09-08 -- there is no VFR-advisory mode), and
persistence. PA3 widened the route slot to a leg (path terminator, course,
distance, altitude/speed, segment, flags); PA4 (fix-gateway#28) adds Tier-1
path-terminator geometry (IF/TF/CF/DF), rejects a route containing any other
terminator outright (guardrail 1 -- this module writes the reason to
``FPLMSG`` and leaves the previously loaded route untouched) and flies a
vector leg (VA/VM/FM/VI) as a SUSP annunciated ``FPLPHASE=VECTORS``
(guardrail 4). PA13 (fix-gateway#29) adds RF/AF arcs, CA/FA
altitude-terminated legs (reading ``ALT`` by default, ``altitude_key``
below) and HM/HF/HA/PI holds and procedure turns. RS1 (fix-gateway#39)
adds the segment table: validated on every commit, persisted with the
route, and reported as ``FPLACTSEG``/``FPLSEGREM``. TURN3 (AER-5418)
publishes each slot's fly-by turn anticipation, ``FPLfTA``, so the map
draws the turn arc the needle is measured from.

The navigation logic itself lives in :mod:`fixgw.plugins.flightplan.engine`
(pure Python, no fixgw.database dependency) so it is directly unit testable;
this module is the callback/persistence wiring, precedented by
``plugins/compute.py`` (callbacks), ``plugins/state_persist`` (atomic JSON,
restore-after-delay) and ``plugins/skel.py`` (lifecycle).

Config (``connections/flightplan.yaml``)::

    flightplan:
      load: FLIGHTPLAN
      module: fixgw.plugins.flightplan
      state_file: "{CONFIG}/flightplan_state.json"   # optional; default shown
      restore_delay: 2.0       # a commit or command inside it wins (BRF46)
      rate_hz: 5
      turn_bank_deg: 15.0      # fly-by turns (TURN1)
      # roll_rate_dps: 5       # the roll-in lead; the preference by default (ROLLIN2)
      turn_rate_deg_s: 3.0     # hold turns
      terminal_nm: 30
      approach_ramp_nm: 2.0
      alert_s: 10
      integrity_key: GPS_PROTECTION_HORIZ   # HPL1: a protection level
      stand_in_key: GPS_ACCURACY_HORIZ     # with none, unmonitored; "" disables
      hal_nm: {enr: 2.0, term: 1.0, lnav: 0.3}
      altitude_key: ALT        # PA13: CA/FA/HA termination input; "" disables it
      raim:                    # RAIM3: prediction from the makerplane-data gnss pack
        pack: ""               # default <data root>/gnss/current/gnss.json
        window_min: 15         # +- the ETA, destination, FAF and FPLCMD RAIM
        max_age_days: 90       # an older almanac is NO DATA
        plan_speed_kt: 120     # ETAs below 30 kt of groundspeed (on the ground)
        mask_deg: 5.0
        baro: false            # baro aiding assumed (TSO-C129); off is the cautious side
      # VNAV2b/VNAV2c: the approach service level and the vertical deviation
      vertical_levels: [LPV, LP, LNAV/VNAV, LNAV+V]   # the cap; [] is lateral only
      vertical_altitude_key: TALT            # geometric MSL altitude the coded path is measured against
      fas_altitude_key: GPS_ELLIPSOID_ALT    # height above the ellipsoid the FAS glidepath is measured against
      vpl_key: GPS_PROTECTION_VERT           # the vertical protection level (HPL1)
      procedures_pack: ""      # default <data root>/procedures/current/procedures.sqlite

RAIM3 (AER-8027) predicts fault-detection availability from the gnss pack
(:mod:`fixgw.plugins.flightplan.raim_predict`): on request (``FPLCMD RAIM``,
answered on ``RAIMPRED``/``RAIMPREDID``/``RAIMPREDT``/``RAIMPREDOUT``) and
automatically on activation, route commit and approach arm (``RAIMAUTO``, an
advisory on ``FPLMSG`` when it is unavailable). ``RAIMDATAAGE`` is the
almanac's age, failed with no pack. A prediction advises: it never changes
FPLAPR or FPLINTEG.

FUELRING4 (fix-gateway#681) adds the plan's flight rules and alternate
(``FPLCMD RULES``/``ALTN``, published as ``FPLRULES``, ``FPLALTN``,
``FPLALTNLAT``/``FPLALTNLON`` and ``FPLALTNDIS``) and the destination slot,
``FPLDESTIDX``, for the fuel plugin's reserve.

VNAV2b (fix-gateway#663) adds the vertical half
(:mod:`fixgw.plugins.flightplan.vertical`): ``FPLAPRLVL``, ``FPLVMODE``,
``FPLVDEV``, ``FPLVDEVFS``, ``FPLVDEVV``, ``FPLVFLGC``, ``FPLGSI`` and
``FPLGSV``, for LNAV/VNAV and LNAV+V on the approach's coded vertical angle.
VNAV2c (fix-gateway#664) adds LP and LPV from the approach's FAS data block,
its CRC re-checked on load, offered only while GPS_PROTECTION_HORIZ and
GPS_PROTECTION_VERT are inside the block's HAL and VAL. The path and the
block come from the procedures pack
(:mod:`fixgw.plugins.flightplan.procedures_pack`), looked up on every
accepted commit and on restore. A database without the keys turns it off.
"""

import json
import os
import threading
import time

import fixgw.plugin as plugin
import fixgw.roll_rate as roll_rate
from fixgw import command_line, geo
from fixgw.data_root import pack_path, pack_stamp
from fixgw.plugins.flightplan import procedures_pack, raim_predict
from fixgw.plugins.flightplan import vertical as vnav
from fixgw.plugins.flightplan.engine import (
    ACTIVATING_VERBS, APR_ARMED, APR_NONE, PROC_FIELDS, SEGKIND_AIRWAY, SEGKIND_WAYPOINT, STATE_OBS, Engine,
    RouteRejected, Segment, Waypoint,
)
from fixgw.raim import pack as gnss_pack
from fixgw.request_channel import RequestChannel

GPS_ACCURACY_FT_PER_NM = vnav.FT_PER_NM

#: Accuracy keys (HFOM and kin): never a protection level, so never the
#: gate's integrity_key.  An install's connections/flightplan.yaml from
#: before HPL1 names GPS_ACCURACY_HORIZ there, and config seeding never
#: replaces it, so the name is read as the stand-in it always was (HPL1).
ACCURACY_KEYS = ("GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL")

#: RAIM3: where the device's updater installs the gnss pack, under its
#: data root (makerplane-data docs/gnss.md).
GNSS_PACK = os.path.join("gnss", "current", "gnss.json")
#: The RAIM3 output keys; a database without them turns RAIM off.
RAIM_KEYS = ("RAIMPRED", "RAIMPREDID", "RAIMPREDT", "RAIMPREDOUT", "RAIMAUTO", "RAIMDATAAGE")
#: FUELRING4's keys: the flight rules, the alternate and the destination
#: slot. A database without them turns RULES and ALTN off.
FLIGHT_KEYS = ("FPLRULES", "FPLALTN", "FPLALTNLAT", "FPLALTNLON", "FPLALTNDIS", "FPLDESTIDX")
#: VNAV2b's output keys. A database without them turns vertical guidance off.
VERTICAL_KEYS = ("FPLAPRLVL", "FPLVMODE", "FPLVDEV", "FPLVDEVFS", "FPLVDEVV", "FPLVFLGC", "FPLGSI", "FPLGSV")
#: get_status()'s words for the last automatic prediction.
RAIM_STATUS_WORDS = {raim_predict.RAIM_NONE: "no plan", raim_predict.RAIM_COMPUTING: "computing",
                     raim_predict.RAIM_AVAILABLE: "available", raim_predict.RAIM_UNAVAILABLE: "unavailable:",
                     raim_predict.RAIM_NO_DATA: "no data:"}
#: How often RAIMDATAAGE is recomputed (and the pack looked for), seconds.
RAIM_AGE_CHECK_S = 60.0

#: FPLfTA rewrites that only follow the groundspeed are paced to this
#: (TURN3): each one makes the map rebuild the route's paths.
TA_INTERVAL_S = 1.0


def _state_range_gap(parent):
    """The installed FPLSTATE range, as text, when it cannot carry every
    state the engine publishes; None when it can (AER-6144).

    database/flightplan.yaml is config: an install whose copy was edited
    keeps it across upgrades (the new one lands beside it as ``.dist``), and
    the database clamps an out-of-range write without a flag. A pre-OBS2
    file (``max: 3``) therefore turned STATE_OBS into SUSP on the bus."""
    try:
        item = parent.db_get_item("FPLSTATE")
    except KeyError:
        return None   # no FPLSTATE at all: nothing is clamped
    lo, hi = item.min, item.max
    if (lo is None or lo <= 0) and (hi is None or hi >= STATE_OBS):
        return None
    return f"min {lo}, max {hi}"


def _has_proc_idents(parent):
    """Whether the database has the segment table's coded procedure fields
    (FPLSfPID/TRN/RWY, FPLX7). An install whose database/flightplan.yaml
    predates them carries them as empty: nothing is read or written."""
    try:
        for field in PROC_FIELDS:
            parent.db_get_item(f"FPLS1{field}")
        return True
    except KeyError:
        return False


def _has_keys(parent, keys):
    try:
        for key in keys:
            parent.db_get_item(key)
        return True
    except KeyError:
        return False


def _raim_settings(raim, cfg):
    hal = cfg.get("hal_nm", {"enr": 2.0, "term": 1.0, "lnav": 0.3})
    return raim_predict.Settings(
        window_s=float(raim.get("window_min", 15)) * 60.0,
        max_age_days=float(raim.get("max_age_days", 90)),
        plan_speed_kt=float(raim.get("plan_speed_kt", 120)),
        mask_deg=float(raim.get("mask_deg", 5.0)),
        baro=bool(raim.get("baro", False)),
        terminal_nm=float(cfg.get("terminal_nm", 30.0)),
        hal_nm=tuple(sorted({"enr": 2.0, "term": 1.0, "lnav": 0.3, **hal}.items())),
    )


def _quality_ok(value_tuple):
    # (value, annunciate, old, bad, fail, secfail)
    return not (value_tuple[2] or value_tuple[3] or value_tuple[4])


class MainThread(threading.Thread):
    def __init__(self, parent):
        super().__init__()
        self.getout = False
        self.parent = parent
        self.log = parent.log
        cfg = parent.config

        self.state_range_gap = _state_range_gap(parent)
        self.proc_idents = _has_proc_idents(parent)
        self.raim_keys = _has_keys(parent, RAIM_KEYS)
        if not self.raim_keys:
            self.log.warning("flightplan: no RAIM keys in the database, so RAIM prediction is off "
                             "(FPLCMD RAIM answers 'RAIM N/A DATABASE'). The installed "
                             "database/flightplan.yaml predates RAIM3; merge the .dist beside it")
        self.flight_keys = _has_keys(parent, FLIGHT_KEYS)
        if not self.flight_keys:
            self.log.warning("flightplan: no FPLRULES/FPLALTN keys in the database, so the flight rules "
                             "and the alternate are off (FPLCMD RULES and ALTN answer 'PARSE'). The "
                             "installed database/flightplan.yaml predates FUELRING4; merge the .dist beside it")
        # CRSVAR2: without FPLfCRSVAR every coded course is made true with the
        # live MAGVAR, as before it.
        self.crsvar_keys = _has_keys(parent, ["FPL1CRSVAR"])
        if not self.crsvar_keys:
            self.log.warning("flightplan: no FPLfCRSVAR keys in the database, so coded courses are made "
                             "true with the live MAGVAR. The installed database/flightplan.yaml predates "
                             "CRSVAR2; merge the .dist beside it")
        self.vertical_keys = _has_keys(parent, VERTICAL_KEYS)
        if not self.vertical_keys:
            self.log.warning("flightplan: no FPLAPRLVL/FPLVDEV keys in the database, so vertical guidance is "
                             "off. The installed database/flightplan.yaml predates VNAV2b; merge the .dist "
                             "beside it")
        if self.state_range_gap is not None:
            self.log.error(
                f"flightplan: the database declares FPLSTATE {self.state_range_gap}, "
                f"which cannot carry OBS (FPLSTATE {STATE_OBS}): OBS is refused "
                f"(FPLMSG 'OBS N/A DATABASE'). The installed database/flightplan.yaml "
                f"predates OBS2; replace it with the flightplan.yaml.dist beside it "
                f"or merge its FPLSTATE entry"
            )

        self.engine = Engine(
            {
                "terminal_nm": cfg.get("terminal_nm", 30.0),
                "approach_ramp_nm": cfg.get("approach_ramp_nm", 2.0),
                "turn_rate_deg_s": cfg.get("turn_rate_deg_s", 3.0),
                "turn_bank_deg": cfg.get("turn_bank_deg", 15.0),
                # ROLLIN2: one rate with the guidance computer's roll
                "roll_rate_dps": roll_rate.resolve(cfg, plugin.preferences, self.log, "flightplan"),
                "alert_s": cfg.get("alert_s", 10.0),
                "hal_nm": cfg.get("hal_nm", {"enr": 2.0, "term": 1.0, "lnav": 0.3}),
                "obs_available": self.state_range_gap is None,
                "raim_available": self.raim_keys,
                "rules_available": self.flight_keys,
                # MISSHDG1: a heading leg's coded turn goes out on FPLTURN;
                # without the key it would be flown the short way, so the
                # leg stays VECTORS (Architecture, AER-9639).
                "heading_legs": _has_keys(parent, ("FPLTURN",)),
                "vertical_levels": cfg.get("vertical_levels", list(vnav.LEVELS))
                if self.vertical_keys else [],
            }
        )
        # VNAV2b: the inputs of the vertical half. As integrity_key: a VPL
        # that was never written means the source has no vertical integrity
        # data, and the approach gets its lateral level only.
        self.vpl_key = self._known_key(cfg.get("vpl_key", "GPS_PROTECTION_VERT") or None, "vpl_key")
        self.vertical_altitude_key = self._known_key(cfg.get("vertical_altitude_key", "TALT") or None,
                                                     "vertical_altitude_key")
        # VNAV2c: the FAS block's LTP height is above the ellipsoid, so LPV
        # is measured against the GPS height above it, never MSL.
        self.fas_altitude_key = self._known_key(cfg.get("fas_altitude_key", "GPS_ELLIPSOID_ALT") or None,
                                                "fas_altitude_key")
        self._procedures_pack_cfg = cfg.get("procedures_pack") or ""
        self._vpl_seen = False
        self.vertical_status = "no approach"

        # RAIM3: predictions run on their own thread (_raim_loop), because a
        # long route is a few hundred of them. A trigger leaves a job here,
        # the newest of each kind replacing an older one still waiting.
        raim = cfg.get("raim") or {}
        self.raim_settings = _raim_settings(raim, cfg)
        self._raim_pack_cfg = raim.get("pack") or ""
        self._raim_lock = threading.Lock()
        self._raim_wake = threading.Event()
        self._raim_auto_job = None
        self._raim_req_job = None
        self._raim_pack = None
        self._raim_pack_stamp = False   # never looked
        self._raim_pack_reason = raim_predict.NO_PACK
        self._raim_age_time = None
        self._raim_prev_apr = None
        self._raim_last_advisory = None
        self.raim_status = "not run"
        # The prediction's clock: the wall clock, which is UTC. A test sets
        # its own, so a recorded almanac keeps its age.
        self.raim_clock = time.time
        self._raim_thread = threading.Thread(target=self._raim_loop, name="flightplan-raim", daemon=True)

        config_dir = cfg.get("CONFIGPATH", ".")
        default_path = os.path.join(config_dir, "flightplan_state.json")
        # "{CONFIG}" expands to the config directory, as for canfix's mapfile.
        self.state_file = cfg["state_file"].format(CONFIG=config_dir) if "state_file" in cfg else default_path
        self.restore_delay = float(cfg.get("restore_delay", 2.0))
        self.rate_hz = float(cfg.get("rate_hz", 5.0))
        self.min_interval = 1.0 / self.rate_hz if self.rate_hz > 0 else 0.0
        # HPL1: the gate reads a protection level.  With none written, it
        # falls back to the accuracy stand-in and publishes FPLINTMON false
        # (integrity unmonitored), never a restriction.
        self.integrity_key = cfg.get("integrity_key", "GPS_PROTECTION_HORIZ") or None
        self.stand_in_key = cfg.get("stand_in_key", "GPS_ACCURACY_HORIZ") or None
        if self.integrity_key in ACCURACY_KEYS:
            self.log.warning(
                f"flightplan: integrity_key {self.integrity_key} is an accuracy figure, not a "
                f"protection level; it is used as the stand-in, with integrity annunciated as "
                f"unmonitored (FPLINTMON false). Set integrity_key: GPS_PROTECTION_HORIZ and "
                f"stand_in_key: {self.integrity_key} in connections/flightplan.yaml"
            )
            self.stand_in_key, self.integrity_key = self.integrity_key, None
        self.integrity_key = self._known_key(self.integrity_key, "integrity_key")
        self.stand_in_key = self._known_key(self.stand_in_key, "stand_in_key")
        # As GPS_FIX_TYPE below: a protection level that has never been
        # written means the installation has no integrity monitor; one that
        # was written and went old means the monitor's link died (LOI).
        self._protection_seen = False
        self._intmon_out = self._known_key("FPLINTMON", "FPLINTMON output")
        # PA13: the termination input for CA/FA and HA holds. "ALT" (Indicated
        # Altitude, database/ahrs.yaml, ft) is published by mavlink and by
        # the bench's X-Plane source (gpsd writes TALT, never ALT; see the
        # register's ALT row for every writer) -- unlike integrity_key, this has a real
        # bench source, so it defaults on rather than off.
        self.altitude_key = cfg.get("altitude_key", "ALT") or None

        # _maybe_persist runs on this thread's 1 Hz loop and inside the
        # LAT/LONG and FPLCMD callbacks, on the writer's thread. Both write
        # the one .tmp path: unserialized, one replace() takes the other's
        # file and the second fails ENOENT, or an older snapshot lands over a
        # newer one (fix-gateway#169).
        self._persist_lock = threading.Lock()
        # FPLfTA as last written, by 0-based slot (TURN3).
        self._ta_written = {}
        self._ta_act_leg = None
        self._ta_time = 0.0
        self._ta_missing = False
        self._turn_missing = False
        self._phase_written = ""    # FPLPHASE as last written (MISSHDG1's write order)
        self._hold_entry_missing = False
        self._dest_missing = False
        self._last_update_time = 0.0
        self._restoring = False
        self._last_persisted = None
        # Nothing is persisted until _restore() has run. LAT/LONG callbacks
        # drive the guidance cycle (and its persist hook) from the first live
        # position write, which on a real GPS lands inside restore_delay while
        # the engine is still empty -- persisting then replaced the plan on
        # disk before it was read (fix-gateway#50).
        self._restore_done = False
        # BRF46: a route commit or command the engine accepted before
        # _restore() ran is the pilot's newer intent; the restore stands down
        # rather than replace it, and its republish would also have written
        # the old plan back over the committed slots on the bus. The lock
        # makes the check and the restore one step against a commit landing
        # on the writer's thread in between; re-entrant because the
        # republish fires this thread's own FPLSEQ callback.
        # FPLTHREAD1: it is the engine's one lock. A commit, a command, a
        # guidance cycle and the persisted snapshot each hold it; without it
        # a cycle on the 1 Hz thread or a LAT/LONG writer's thread landed
        # inside load_route, between the new route and the active leg's move
        # onto it. Taken before _persist_lock and _raim_lock, never after.
        self._bus_intent_before_restore = False
        self._restore_lock = threading.RLock()
        # LAT/LONG default to 0.0 and are not flagged "old" until their tol
        # elapses -- the same grace window _read_integrity relies on for
        # GPS_FIX_TYPE/GPS_ACCURACY_HORIZ. For a position input that is
        # trusted for real geometry (unlike the integrity keys, where "no
        # data yet" is itself a valid, expected state), that grace window is
        # dangerous: the periodic 1Hz tick can run guidance -- including
        # fly-by auto-sequencing -- against (0, 0) before any real LAT/LONG
        # write has ever landed this process, silently discarding a restored
        # Direct-To. Gate on an actual write, not just "not old".
        self._position_seen = False
        # AER-4217: GPS_FIX_TYPE going "old" means two different things. If it
        # reads never written, the installation has no fix-type source (the
        # bench's X-Plane FMS) and the gate is skipped. If it was publishing
        # and stopped, the receiver or its link is dead, and that is a failed
        # input. The database's own written flag says which, not a latch
        # here: compute's position select takes back a value no slot wrote
        # (FIXLATCH1), and a latch would hold a test feed's one write as a
        # dead receiver until a restart.

        # A flag change on FPLCMD is not a second command, and one on FPLSEQ
        # is not a commit: it would load whatever is half-staged in the slots
        # (CMDREPLAY1; FPLREQ1).
        self.channel = RequestChannel(self.parent)
        self.channel.listen("FPLSEQ", self._on_fplseq)
        self.channel.listen("FPLCMD", self._on_fplcmd)
        self.parent.db_callback_add("LAT", self._on_position)
        self.parent.db_callback_add("LONG", self._on_position)
        if self.integrity_key:
            self.parent.db_callback_add(self.integrity_key, self._on_protection)
        if self.vpl_key:
            self.parent.db_callback_add(self.vpl_key, self._on_vpl)

    # ------------------------------------------------------------------
    # DB helpers
    # ------------------------------------------------------------------
    def _read(self, key):
        return self.parent.db_read(key)[0]

    def _read_tuple(self, key):
        return self.parent.db_read(key)

    def _setval(self, key, value, fail=False, bad=False):
        item = self.parent.db_get_item(key)
        # Value and flags in one write, so a subscriber never sees the new
        # value under the old flags -- e.g. a placeholder WPLAT 0.0 still
        # marked valid for one callback as a plan is cleared (NULLWP1).
        item.value = (value, item.annunciate, bool(bad), bool(fail))

    # ------------------------------------------------------------------
    # Route block
    # ------------------------------------------------------------------
    def _on_fplseq(self, _seq):
        with self._restore_lock:
            if self._restoring:
                return
            self._load_route_from_db()

    def _load_route_from_db(self):
        count = int(self._read("FPLCOUNT"))
        name = self._read("FPLNAME")
        seq = int(self._read("FPLSEQ"))
        waypoints = []
        for i in range(1, count + 1):
            waypoints.append(
                Waypoint(
                    id=self._read(f"FPL{i}ID"),
                    lat=self._read(f"FPL{i}LAT"),
                    lon=self._read(f"FPL{i}LON"),
                    type=int(self._read(f"FPL{i}TYPE")),
                    pt=self._read(f"FPL{i}PT"),
                    crs=self._read(f"FPL{i}CRS"),
                    dst=self._read(f"FPL{i}DST"),
                    alt=self._read(f"FPL{i}ALT"),
                    spd=int(self._read(f"FPL{i}SPD")),
                    sgi=int(self._read(f"FPL{i}SGI")),
                    flags=int(self._read(f"FPL{i}FLAGS")),
                    ctrlat=self._read(f"FPL{i}CTRLAT"),
                    ctrlon=self._read(f"FPL{i}CTRLON"),
                    turn=self._read(f"FPL{i}TURN"),
                    crsvar=self._read(f"FPL{i}CRSVAR") if self.crsvar_keys else "",
                )
            )
        # FPLSEGCNT is range-clamped by the database to the slot count, and
        # the table has one row per slot, so every FPLS<k> read here
        # exists; the engine checks the table against the slots.
        segments = []
        for k in range(1, int(self._read("FPLSEGCNT")) + 1):
            kind = int(self._read(f"FPLS{k}KIND"))
            # FPLX7: only a procedure row carries a coded ident.  A waypoint
            # or airway row takes none, whatever an earlier commit left on
            # the bus (an editor from before FPLX7 writes six fields a row).
            coded = self.proc_idents and kind not in (SEGKIND_WAYPOINT, SEGKIND_AIRWAY)
            segments.append(
                Segment(
                    kind=kind,
                    id=self._read(f"FPLS{k}ID"),
                    ent=self._read(f"FPLS{k}ENT"),
                    ext=self._read(f"FPLS{k}EXT"),
                    first=int(self._read(f"FPLS{k}FIRST")),
                    last=int(self._read(f"FPLS{k}LAST")),
                    **({f.lower(): self._read(f"FPLS{k}{f}") or "" for f in PROC_FIELDS}
                       if coded else {}),
                )
            )
        try:
            dropped = self.engine.load_route(
                waypoints, name, seq, segments,
                aprtype=self._read("FPLAPRTYPE"),
                dbcyc=self._read("FPLDBCYC"),
            )
        except RouteRejected as r:
            # Guardrail 1 (PA4): never a partial load -- the previously
            # loaded route (if any) is exactly as engine.load_route left
            # it. FPLSEQ has already landed on the bus at the rejected
            # value; a corrected route needs its own new FPLSEQ to retry.
            self.parent.db_write("FPLMSG", r.reason)
            self.log.warning(f"flightplan: rejected route '{name}' (FPLSEQ {seq}): {r.reason}")
            return
        # FPLLDSEQ (PA8): the commit the engine now flies. After a rejection
        # it keeps the previous value, so a display can tell the slots on the
        # bus (the refused route) from the route actually loaded.
        self.parent.db_write("FPLLDSEQ", seq)
        if not self._restore_done:
            self._bus_intent_before_restore = True
        # HOLDFIX0: why the commit dropped the active leg. After FPLLDSEQ,
        # never before it: an FPLMSG that lands while a commit is still
        # unanswered is that commit's refusal to the pyEfis FPL page (G61).
        if dropped:
            self.parent.db_write("FPLMSG", dropped)
        self._look_up_vertical_path()
        # The outputs now, not on the next position write: a kept leg has
        # moved slot, and FPLACTLEG must not name the old slot in the new
        # route.
        self._run_update_cycle()
        self._raim_auto("route commit", quiet=bool(dropped))

    def _republish_route(self):
        for i, wp in enumerate(self.engine.route, start=1):
            self.parent.db_write(f"FPL{i}ID", wp.id)
            self.parent.db_write(f"FPL{i}LAT", wp.lat)
            self.parent.db_write(f"FPL{i}LON", wp.lon)
            self.parent.db_write(f"FPL{i}TYPE", wp.type)
            self.parent.db_write(f"FPL{i}PT", wp.pt)
            self.parent.db_write(f"FPL{i}CRS", wp.crs)
            self.parent.db_write(f"FPL{i}DST", wp.dst)
            self.parent.db_write(f"FPL{i}ALT", wp.alt)
            self.parent.db_write(f"FPL{i}SPD", wp.spd)
            self.parent.db_write(f"FPL{i}SGI", wp.sgi)
            self.parent.db_write(f"FPL{i}FLAGS", wp.flags)
            self.parent.db_write(f"FPL{i}CTRLAT", wp.ctrlat)
            self.parent.db_write(f"FPL{i}CTRLON", wp.ctrlon)
            self.parent.db_write(f"FPL{i}TURN", wp.turn)
            if self.crsvar_keys:
                self.parent.db_write(f"FPL{i}CRSVAR", wp.crsvar)
        self.parent.db_write("FPLCOUNT", len(self.engine.route))
        self.parent.db_write("FPLNAME", self.engine.route_name)
        for k, seg in enumerate(self.engine.segments, start=1):
            self.parent.db_write(f"FPLS{k}KIND", seg.kind)
            self.parent.db_write(f"FPLS{k}ID", seg.id)
            self.parent.db_write(f"FPLS{k}ENT", seg.ent)
            self.parent.db_write(f"FPLS{k}EXT", seg.ext)
            self.parent.db_write(f"FPLS{k}FIRST", seg.first)
            self.parent.db_write(f"FPLS{k}LAST", seg.last)
            if self.proc_idents:
                for f in PROC_FIELDS:
                    self.parent.db_write(f"FPLS{k}{f}", getattr(seg, f.lower()))
        self.parent.db_write("FPLSEGCNT", len(self.engine.segments))
        self.parent.db_write("FPLAPRTYPE", self.engine.aprtype)
        self.parent.db_write("FPLDBCYC", self.engine.dbcyc)
        if self.engine.seq is not None:
            self.parent.db_write("FPLSEQ", self.engine.seq)
            self.parent.db_write("FPLLDSEQ", self.engine.seq)

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------
    def _on_fplcmd(self, cmd_str):
        if not cmd_str:
            return
        verb = command_line.verb(cmd_str)
        with self._restore_lock:
            self._handle_command(cmd_str, verb)

    def _handle_command(self, cmd_str, verb):
        position = self._position_tuple()
        dto = self._read_dto_staging()
        ack, msg = self.engine.handle_command(cmd_str, position, dto)
        request = self.engine.raim_request
        # Only an activating command is plan intent: a RAIM request or a
        # CDI scale changes no plan, so it does not stand the restore
        # down (FPLREQ1).
        if ack > 0 and verb in ACTIVATING_VERBS and not self._restore_done:
            self._bus_intent_before_restore = True
        if request is not None:
            # Computing before the ack, so a head that reads RAIMPRED on the
            # ack never sees the previous answer as this one's.
            self._raim_request(request, position)
        # FPLMSG first: a consumer acts on the FPLCMDACK change (Appendix C)
        # and reads the reason then, so it must already be on the bus.
        if msg:
            self.parent.db_write("FPLMSG", msg)
        self.parent.db_write("FPLCMDACK", ack)
        self._run_update_cycle()
        if ack > 0 and verb in ACTIVATING_VERBS:
            self._raim_auto("activation", quiet=bool(msg))

    def _read_dto_staging(self):
        ident = self._read("DTOID")
        if not ident:
            return None
        return (ident, self._read("DTOLAT"), self._read("DTOLON"), int(self._read("DTOTYPE")))

    def _position_tuple(self):
        lat_t = self._read_tuple("LAT")
        lon_t = self._read_tuple("LONG")
        ok = self._position_seen and _quality_ok(lat_t) and _quality_ok(lon_t)
        return (lat_t[0], lon_t[0], ok, self._read_track())

    def _read_track(self):
        """TRACK, the true ground track every position source writes, or
        None when it is old, bad, failed or not in the database. ACT on a DF
        flies its coded turn from it (AER-6294); without it ACT onto a coded
        DF is refused (ACT N/A NO TRACK)."""
        try:
            trk_t = self._read_tuple("TRACK")
        except KeyError:
            return None
        return trk_t[0] if _quality_ok(trk_t) else None

    # ------------------------------------------------------------------
    # Guidance cycle
    # ------------------------------------------------------------------
    def _on_position(self, key, value, udata=None):
        if not isinstance(value, tuple):
            return
        self._position_seen = True
        now = time.time()
        if now - self._last_update_time < self.min_interval:
            return
        self._last_update_time = now
        self._run_update_cycle(now)

    def _on_protection(self, key, value, udata=None):
        # Only a write makes a protection-level source. The database also
        # calls this when the key expires -- (value, annunciate, old=True,
        # ...) -- and a never-written key expires about 3 s after startup,
        # which would otherwise read as "was publishing and went silent"
        # (AER-4464, after fix-gateway 21d06fa made every expiry notify).
        if isinstance(value, tuple) and len(value) > 2 and value[2]:
            return
        self._protection_seen = True

    def _on_vpl(self, key, value, udata=None):
        # As _on_protection: an expiry is not a write.
        if isinstance(value, tuple) and len(value) > 2 and value[2]:
            return
        self._vpl_seen = True

    def _known_key(self, key, what):
        # A database from before HPL1 (an edited install copy) lacks the new
        # keys: run as if nothing writes them, and say so once.
        if not key:
            return None
        try:
            self.parent.db_get_item(key)
        except KeyError:
            self.log.warning(f"flightplan: no {key} in the database, so {what} is off. "
                             f"The installed database predates HPL1; merge the .dist beside it")
            return None
        return key

    def _position_time(self):
        # When the position was produced: the older of the two halves.
        return min(self.parent.db_get_item("LAT").timestamp, self.parent.db_get_item("LONG").timestamp)

    def _read_integrity(self):
        fix_t = self._read_tuple("GPS_FIX_TYPE")
        if fix_t[2] and not self.parent.db_get_item("GPS_FIX_TYPE").written:  # old -- no source (X-Plane's FMS)
            fix_type_ok = None
        elif fix_t[2]:  # old -- was publishing and went silent (AER-4217)
            fix_type_ok = False
        else:
            fix_type_ok = (fix_t[0] >= 3) and not fix_t[4]

        # HPL1: (bound in nm or None, monitored).  A protection level, once
        # its writer has written: live and valid, it is the bound; flagged
        # bad or failed (the receiver has none to give) or gone old (the
        # writer died), the bound is infinite and the gate raises LOI.
        # Never written: integrity is unmonitored, and the accuracy
        # stand-in is the bound if it is live, else there is none.
        if self.integrity_key and self._protection_seen:
            pl_t = self._read_tuple(self.integrity_key)
            if not _quality_ok(pl_t):
                return fix_type_ok, float("inf"), True
            return fix_type_ok, pl_t[0] / GPS_ACCURACY_FT_PER_NM, True

        accuracy_nm = None
        if self.stand_in_key:
            acc_t = self._read_tuple(self.stand_in_key)
            if not acc_t[2]:
                accuracy_nm = acc_t[0] / GPS_ACCURACY_FT_PER_NM
        return fix_type_ok, accuracy_nm, False

    def _read_vertical_inputs(self, hpl_ft=None):
        """The vertical half's inputs: the VPL (never written, invalid or a
        value in ft), the geometric altitude and the height above the
        ellipsoid (None while old, bad, failed or never written), and
        hpl_ft, the live protection level the integrity gate read, if any."""
        vpl, vpl_ft = vnav.VPL_NEVER, None
        if self.vpl_key and self._vpl_seen:
            vpl_t = self._read_tuple(self.vpl_key)
            if _quality_ok(vpl_t):
                vpl, vpl_ft = vnav.VPL_OK, vpl_t[0]
            else:
                vpl = vnav.VPL_INVALID
        alt_ft = None
        if self.vertical_altitude_key:
            alt_t = self._read_tuple(self.vertical_altitude_key)
            if _quality_ok(alt_t) and self.parent.db_get_item(self.vertical_altitude_key).written:
                alt_ft = alt_t[0]
        ell_ft = None
        if self.fas_altitude_key:
            ell_t = self._read_tuple(self.fas_altitude_key)
            if _quality_ok(ell_t) and self.parent.db_get_item(self.fas_altitude_key).written:
                ell_ft = ell_t[0]
        return vnav.Inputs(vpl=vpl, vpl_ft=vpl_ft, alt_ft=alt_ft, hpl_ft=hpl_ft, ell_alt_ft=ell_ft)

    def _look_up_vertical_path(self, restoring=False):
        """The loaded approach's coded path and FAS block from the
        procedures pack, given to the engine. Read on every accepted commit
        and on restore: the pack is a file, and a commit is rare. The FAS
        block's CRC is re-checked here, each time it is loaded."""
        if not self.vertical_keys:
            return
        e = self.engine
        pack_file = pack_path(procedures_pack.PROCEDURES_PACK, self._procedures_pack_cfg)
        found = procedures_pack.look_up(pack_file, e.route, e.segments, e.dbcyc)
        path, reason, fas = found.path, found.reason, found.fas
        e.set_vertical_path(path, restoring=restoring, fas=fas)
        if path is not None:
            scale = (f"TCH {path.tch_ft:.0f} ft" if path.tch_ft is not None
                     else "no TCH: full scale to the threshold")
            self.vertical_status = f"{path.map_id} {path.angle_deg:.2f} deg, {scale}"
        else:
            self.vertical_status = reason
        if fas is not None:
            self.vertical_status += f"; {fas.level} {fas.ref_path_ident} {fas.angle_deg:.2f} deg"
        elif found.fas_reason not in (reason, procedures_pack.NO_FAS):
            self.vertical_status += f"; {found.fas_reason}"
        if path is None and reason != procedures_pack.NO_APPROACH:
            self.log.info(f"flightplan: no coded vertical path for the loaded approach ({reason}): "
                          f"no LNAV/VNAV or LNAV+V")
        if found.fas_reason == procedures_pack.FAS_BAD_CRC:
            self.log.warning("flightplan: the loaded approach's FAS data block fails its CRC: "
                             "LP and LPV are refused")
        elif fas is None and found.fas_reason not in (procedures_pack.NO_APPROACH, procedures_pack.NO_FAS):
            self.log.info(f"flightplan: no FAS block for the loaded approach ({found.fas_reason}): "
                          f"no LP or LPV")

    def _read_altitude(self):
        # PA13: None (never terminates a CA/FA/HA leg) when the configured
        # source is disabled or hasn't actively published yet -- the same
        # "no data" treatment _read_integrity already gives the accuracy stand-in.
        if not self.altitude_key:
            return None
        alt_t = self._read_tuple(self.altitude_key)
        return None if alt_t[2] else alt_t[0]

    def _run_update_cycle(self, now=None):
        with self._restore_lock:
            self._update_cycle(now)

    def _update_cycle(self, now):
        now = now if now is not None else time.time()
        lat_t = self._read_tuple("LAT")
        lon_t = self._read_tuple("LONG")
        position_ok = self._position_seen and _quality_ok(lat_t) and _quality_ok(lon_t)
        gs = self._read("GS")
        magvar = self._read("MAGVAR")
        fix_type_ok, accuracy_nm, monitored = self._read_integrity()
        alt_ft = self._read_altitude()

        out = self.engine.update(lat_t[0], lon_t[0], gs, magvar, position_ok, fix_type_ok, accuracy_nm, now, alt_ft,
                                 position_time=self._position_time(), integrity_monitored=monitored,
                                 vertical_inputs=self._read_vertical_inputs(
                                     accuracy_nm * GPS_ACCURACY_FT_PER_NM
                                     if monitored and accuracy_nm is not None and accuracy_nm != float("inf")
                                     else None),
                                 track_true=self._read_track())
        self._write_outputs(out)
        self._write_flight()
        self._write_turn_ta(self.engine.turn_anticipations(gs, magvar), out["act_leg"], now)
        self._maybe_persist()
        # RAIM3: an approach arming starts a prediction. Only from no
        # approach: dropping back from active (LOI) is not a new arm, and a
        # failed cycle carries the last state. A no-leg cycle is flagged
        # failed for its guidance only; its approach state is fresh (NOLEG1).
        apr = out["apr"]
        held = out.get("fail") and not out.get("no_leg")
        if apr == APR_ARMED and self._raim_prev_apr == APR_NONE and not held:
            self._raim_auto("approach arm", quiet=bool(out.get("msg")))
        if not held:
            self._raim_prev_apr = apr
        if self._raim_age_time is None or not 0.0 <= now - self._raim_age_time < RAIM_AGE_CHECK_S:
            self._raim_age_time = now
            self._write_raim_age(self.raim_clock())

    def _write_turn_ta(self, ta, act_leg, now):
        """FPLfTA (TURN3): each slot's fly-by turn anticipation, written
        only where it moved by 0.01 nm. A fix ahead follows the
        groundspeed, so the rewrites are paced to TA_INTERVAL_S; a turn
        appearing or going away, or a new active leg, is written at once.
        Slots past the route that were nonzero are cleared. A clock that
        stepped back does not hold the rewrites off. A database without
        the key (a config edited before TURN3, which an update leaves as
        it was) turns the output off with one log line: guidance does not
        depend on it, and the map then draws square corners."""
        if self._ta_missing:
            return
        n = max([len(ta)] + [i + 1 for i in self._ta_written])
        new = {i: round(ta[i], 2) if i < len(ta) else 0.0 for i in range(n)}
        changed = {i: v for i, v in new.items() if self._ta_written.get(i, 0.0) != v}
        if not changed:
            return
        structural = act_leg != self._ta_act_leg or any(
            (v == 0.0) != (self._ta_written.get(i, 0.0) == 0.0) for i, v in changed.items())
        if not structural and 0.0 <= now - self._ta_time < TA_INTERVAL_S:
            return
        for i, v in changed.items():
            try:
                self.parent.db_write(f"FPL{i + 1}TA", v)
            except KeyError:
                self._ta_missing = True
                self.log.warning("flightplan: no FPL%dTA in the database, so fly-by turns are not "
                                 "published (database/flightplan.yaml predates TURN3)", i + 1)
                return
            self._ta_written[i] = v
        self._ta_act_leg = act_leg
        self._ta_time = now

    def _write_turn(self, turn):
        """FPLTURN (AER-4541): the direction of a DF's coded turn while it
        is flown. A database without the key (a config edited before
        AER-4541) turns the output off with one log line, as FPLfTA does:
        the guidance does not depend on it, and the display then shows no
        turn annunciation."""
        if self._turn_missing:
            return
        try:
            self._setval("FPLTURN", turn)
        except KeyError:
            self._turn_missing = True
            self.engine.heading_legs = False
            self.log.warning("flightplan: no FPLTURN in the database, so a DF's coded turn is not "
                             "annunciated and a missed approach's heading leg is VECTORS "
                             "(database/flightplan.yaml predates AER-4541)")

    def _write_hold_entry(self, out):
        """FPLHOLDSLOT/FPLHOLDENT/FPLHOLDCOMMIT (HOLDENT1): the next hold
        and its entry, predicted or committed. A database without the keys
        (a config edited before HOLDENT1) turns the output off with one log
        line, as FPLTURN does: the hold is flown the same either way, and a
        display then shows no entry."""
        if self._hold_entry_missing:
            return
        try:
            self._setval("FPLHOLDSLOT", out["hold_slot"])
            self._setval("FPLHOLDENT", out["hold_ent"])
            self._setval("FPLHOLDCOMMIT", out["hold_commit"])
        except KeyError:
            self._hold_entry_missing = True
            self.log.warning("flightplan: no FPLHOLDSLOT/FPLHOLDENT/FPLHOLDCOMMIT in the database, so hold "
                             "entries are not published (database/flightplan.yaml predates HOLDENT1)")

    def _write_dest(self, out, fail, bad):
        """FPLDESTDIS/FPLDESTETE (FUELC5): distance and time to the
        destination, the last slot before a loaded missed approach. Same
        flags as FPLREMDIS/FPLREMETE, plus `fail` while the missed is
        flown (the destination is behind, AER-8050). A database without the keys (a config
        edited before FUELC5) turns the output off with one log line, as
        FPLTURN does: guidance does not depend on them."""
        if self._dest_missing:
            return
        fail = fail or out.get("dest_fail", False)
        try:
            self._setval("FPLDESTDIS", out["dest_dis"], fail=fail, bad=bad)
            self._setval("FPLDESTETE", out["dest_ete"], fail=fail, bad=bad or out.get("wp_ete_bad", False))
        except KeyError:
            self._dest_missing = True
            self.log.warning("flightplan: no FPLDESTDIS/FPLDESTETE in the database, so the distance to the "
                             "destination is not published (database/flightplan.yaml predates FUELC5)")

    def _write_flight(self):
        """FPLRULES, FPLALTN*, FPLALTNDIS and FPLDESTIDX (FUELRING4): plan
        facts, written every cycle (tol 5000) whatever the position, so a
        restored plan's rules and alternate are back on the bus within a
        cycle of the restore."""
        if not self.flight_keys:
            return
        f = self.engine.flight_outputs()
        self._setval("FPLRULES", f["rules"])
        self._setval("FPLALTN", f["altn"])
        self._setval("FPLALTNLAT", f["altn_lat"], fail=f["altn_fail"])
        self._setval("FPLALTNLON", f["altn_lon"], fail=f["altn_fail"])
        self._setval("FPLALTNDIS", f["altn_dis"], fail=f["altn_dis_fail"])
        self._setval("FPLDESTIDX", f["dest_idx"], fail=f["dest_idx_fail"])

    def _write_outputs(self, out):
        fail = out.get("fail", False)
        bad = out.get("bad", False)
        wp_ete_bad = out.get("wp_ete_bad", False)
        # Waypoint positions are flagged on whether there IS a waypoint, not on
        # ownship position: a fix's location does not depend on the GPS
        # (NULLWP1).
        wp_fail = out.get("wp_fail", False)
        fr_fail = out.get("fr_fail", False)

        # GOMISS3: FPLSUSPMAP goes 1 before FPLSTATE and FPLTF move into the
        # MAP's suspend, and 0 after they have moved out of it, so a reader
        # between two of these writes never sees the SUSP or the FROM
        # without it (the guidance computer's NAV).
        if out["susp_map"]:
            self._setval("FPLSUSPMAP", out["susp_map"])
        # MISSHDG1 (Architecture, AER-9639): FPLTURN is written before
        # FPLPHASE rises to HEADING, and FPLPHASE leaves HEADING only after
        # the next course and cross-track are written, so a reader between
        # two writes never sees HEADING without its turn, or a course with
        # no cross-track outside HEADING.
        leaving_heading = self._phase_written == "HEADING" and out["phase"] != "HEADING"
        if out["phase"] == "HEADING":
            self._write_turn(out["turn"])
        self._setval("FPLSTATE", out["state"])
        self._setval("FPLACTLEG", out["act_leg"])
        if not leaving_heading:
            self._setval("FPLPHASE", out["phase"])
        self._setval("FPLAPR", out["apr"])
        self._setval("FPLINTEG", out["integ"])
        if self._intmon_out:
            self._setval("FPLINTMON", out["integmon"])
        self._setval("CDISCALE", out["cdiscale"])
        # MISSHDG1: on a heading leg the course is the coded heading, good
        # while the path keys are failed (there is no path).
        self._setval("FPLCRS", out["crs"], fail=fail and not out.get("crs_valid", False), bad=bad)
        self._setval("FPLXTK", out["xtk"], fail=fail, bad=bad)
        self._setval("FPLCDI", out["cdi"], fail=fail, bad=bad)
        self._setval("FPLTF", out["tf"], fail=fail, bad=bad)
        if leaving_heading:
            self._setval("FPLPHASE", out["phase"])
        self._phase_written = out["phase"]
        if not out["susp_map"]:
            self._setval("FPLSUSPMAP", out["susp_map"])
        self._setval("FPLFRLAT", out["fr_lat"], fail=fr_fail)
        self._setval("FPLFRLON", out["fr_lon"], fail=fr_fail)
        self._setval("WPFROM", out["wp_from"])
        self._setval("WPNEXT", out["wp_next"])
        self._setval("WPLAT", out["wp_lat"], fail=wp_fail)
        self._setval("WPLON", out["wp_lon"], fail=wp_fail)
        self._setval("WPNAME", out["wp_name"])
        self._setval("WPDIS", out["wp_dis"], fail=fail, bad=bad)
        self._setval("WPETE", out["wp_ete"], fail=fail, bad=bad or wp_ete_bad)
        self._setval("FPLREMDIS", out["rem_dis"], fail=fail, bad=bad)
        self._setval("FPLREMETE", out["rem_ete"], fail=fail, bad=bad or wp_ete_bad)
        self._write_dest(out, fail, bad)
        self._setval("FPLACTSEG", out["act_seg"])
        self._setval("FPLSEGREM", out["seg_rem"], fail=fail, bad=bad)
        self._setval("FPLALERT", out["alert"])
        if out["phase"] != "HEADING":
            self._write_turn(out["turn"])      # on HEADING, written first (above)
        self._write_hold_entry(out)
        self._write_vertical(out)
        if out.get("msg"):
            self.parent.db_write("FPLMSG", out["msg"])

    def _write_vertical(self, out):
        """VNAV2b's eight keys, every cycle (tol 5000). Validity is a key of
        its own (FPLVDEVV/FPLGSV), so the values carry no flags."""
        if not self.vertical_keys:
            return
        self._setval("FPLAPRLVL", out["aprlvl"])
        self._setval("FPLVMODE", out["vmode"])
        self._setval("FPLVDEV", out["vdev"])
        self._setval("FPLVDEVFS", out["vdevfs"])
        self._setval("FPLVDEVV", out["vdevv"])
        self._setval("FPLVFLGC", out["vflgc"])
        self._setval("FPLGSI", out["gsi"])
        self._setval("FPLGSV", out["gsv"])

    # ------------------------------------------------------------------
    # RAIM prediction (RAIM3)
    # ------------------------------------------------------------------
    def _raim_load_pack(self):
        """The pack, re-read when the file `current` resolves to changes.
        None, with the reason, when there is none or it does not read: a
        pack that is only partly readable is no pack."""
        path = pack_path(GNSS_PACK, self._raim_pack_cfg)
        stamp = pack_stamp(path)
        if stamp == self._raim_pack_stamp:
            return self._raim_pack
        self._raim_pack_stamp = stamp
        self._raim_pack = None
        self._raim_pack_reason = raim_predict.NO_PACK
        if stamp is None:
            self.log.info(f"flightplan: no gnss pack at {path}: RAIM prediction is NO DATA")
            return None
        try:
            self._raim_pack = gnss_pack.load(path)
            self.log.info(f"flightplan: RAIM prediction reads the gnss pack {stamp[0]}")
        except (OSError, gnss_pack.PackError) as e:
            self.log.warning(f"flightplan: the gnss pack {path} does not read ({e}): RAIM prediction is NO DATA")
        return self._raim_pack

    def _write_raim_age(self, now):
        """RAIMDATAAGE: whole days since the almanac's time of
        applicability; failed with no usable pack."""
        if not self.raim_keys:
            return
        with self._raim_lock:
            pack = self._raim_load_pack()
        if pack is None:
            self._setval("RAIMDATAAGE", 0, fail=True)
        else:
            self._setval("RAIMDATAAGE", raim_predict.age_days_now(pack, now))

    def _raim_snapshot(self):
        """What a prediction needs, read now on the triggering thread: the
        plan, the time and the groundspeed."""
        position = self._position_tuple()
        ac = (position[0], position[1]) if position[2] else None
        return raim_predict.build_plan(self.engine, ac), self.raim_clock(), self._read("GS"), ac

    def _raim_auto(self, trigger, quiet=False):
        """Queue the automatic prediction. `quiet`: the trigger posted its
        own FPLMSG (a dropped leg, a SEQ), which the advisory must not
        overwrite before the pilot has read it; RAIMAUTO still answers."""
        if not self.raim_keys:
            return
        plan, now, gs, _ac = self._raim_snapshot()
        with self._raim_lock:
            self._raim_auto_job = {"trigger": trigger, "plan": plan, "now": now, "gs": gs,
                                   "seq": self.engine.seq, "quiet": quiet}
        self._raim_wake.set()

    def _raim_request(self, request, position):
        """FPLCMD RAIM accepted: RAIMPRED computing now, the answer from the
        worker. The time is the request's, else the waypoint's ETA along
        the plan (a slot on it), else straight from the aircraft."""
        plan, now, gs, ac = self._raim_snapshot()
        when = request["utc"]
        if when is None:
            idx = None
            if plan is not None and request["slot"] is not None:
                idx = next((i for i, p in enumerate(plan.points) if p.slot == request["slot"]), None)
            if idx is not None:
                when = raim_predict.etas(plan, now, gs, self.raim_settings)[idx]
            elif ac is not None:
                nm = geo.distance_nm(ac[0], ac[1], request["point"].lat, request["point"].lon)
                when = now + nm / raim_predict.speed_kt(gs, self.raim_settings) * 3600.0
            else:
                when = now
        job = dict(request, utc=int(round(when)),
                   phase=raim_predict.requested_hal_phase(self.engine, request["slot"]))
        # One hold of the lock for the four keys and the handoff, and
        # _raim_answer_request holds it across its check and its writes: an
        # answer to an older request either lands before these, or sees this
        # job waiting and steps aside. Nothing here subscribes to these keys,
        # so the writes cannot re-enter the lock.
        with self._raim_lock:
            self._setval("RAIMPRED", raim_predict.RAIM_COMPUTING)
            self._setval("RAIMPREDID", job["point"].id)
            self._setval("RAIMPREDT", job["utc"])
            self._setval("RAIMPREDOUT", "")
            self._raim_req_job = job
        self._raim_wake.set()

    def _raim_loop(self):
        while not self.getout:
            self._raim_wake.wait(1.0)
            self._raim_wake.clear()
            if not self.getout:
                self._raim_drain()

    def _raim_drain(self):
        """Run every waiting job (the worker thread; tests call it
        directly). One prediction failing is logged and leaves the others."""
        while True:
            with self._raim_lock:
                req, self._raim_req_job = self._raim_req_job, None
                auto = None
                if req is None:
                    auto, self._raim_auto_job = self._raim_auto_job, None
                pack = self._raim_load_pack() if (req or auto) else None
            if req:
                self._raim_run(self._raim_answer_request, req, pack)
            elif auto:
                self._raim_run(self._raim_answer_auto, auto, pack)
            else:
                return

    def _raim_run(self, fn, job, pack):
        try:
            fn(job, pack)
        except Exception:
            self.log.exception("flightplan: RAIM prediction failed")

    def _raim_answer_request(self, job, pack):
        r = raim_predict.predict_point(pack, job["point"].lat, job["point"].lon, job["utc"], job["phase"],
                                       self.raim_settings)
        with self._raim_lock:
            if self._raim_req_job is not None:
                return  # a newer request is waiting: this answer is not its
            self._setval("RAIMPREDOUT", r.first_outage)
            self._setval("RAIMPRED", r.status)

    def _raim_answer_auto(self, job, pack):
        r = raim_predict.predict_auto(pack, job["plan"], job["now"], job["gs"], self.raim_settings)
        self._setval("RAIMAUTO", r.status)
        self.raim_status = " ".join(x for x in (RAIM_STATUS_WORDS[r.status], r.reason or r.msg) if x)
        if r.status == raim_predict.RAIM_NO_DATA:
            self.log.info(f"flightplan: RAIM prediction ({job['trigger']}) is NO DATA: {r.reason}")
        if r.status != raim_predict.RAIM_UNAVAILABLE:
            self._raim_last_advisory = None
            return
        # The advisory once per plan and message; an approach arming says it
        # again, as the reference unit warns at the approach.
        key = (job["seq"], r.msg)
        if not job["quiet"] and (key != self._raim_last_advisory or job["trigger"] == "approach arm"):
            self._raim_last_advisory = key
            self.parent.db_write("FPLMSG", r.msg)
        self.log.info(f"flightplan: RAIM prediction ({job['trigger']}): {r.msg}, "
                      f"{', '.join(raim_predict.format_window(w) for w in r.outages)}")

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------
    def _load_persisted(self):
        try:
            with open(self.state_file, "r") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except Exception as e:
            self.log.warning(f"flightplan: could not read {self.state_file}: {e}")
            return None

    def _restore(self):
        # Persistence opens only once the engine holds what was on disk (or
        # there was nothing to restore): a position callback persisting
        # between the file read and restore_from_dict() would write the empty
        # engine and leave _last_persisted matching it.
        try:
            with self._restore_lock:
                superseded = self._restore_from_file()
        finally:
            self._restore_done = True
        if superseded:
            # The file still holds the old plan: replace it now, not on the
            # next 1 Hz tick, so a restart straight after does not bring it back.
            self._maybe_persist()

    def _restore_from_file(self):
        """True when a commit or command from the bus got in first and the
        file was left unread."""
        if self._bus_intent_before_restore:
            self.log.info(
                f"flightplan: not restoring {self.state_file}: a route commit or command was "
                f"accepted during restore_delay ({self.restore_delay:g} s); flying that instead"
            )
            return True
        data = self._load_persisted()
        if data is None:
            return
        try:
            self.engine.restore_from_dict(data)
        except RouteRejected as r:
            # The same gate a bus commit goes through: a state file that
            # would be rejected from the bus is not flown after a restart
            # either. The engine is untouched (no plan), and the file stays
            # on disk for inspection until the next accepted commit
            # replaces it -- _last_persisted is pointed at the empty state
            # so _maybe_persist does not overwrite it first.
            self.parent.db_write("FPLMSG", r.reason)
            self.log.warning(f"flightplan: not restoring {self.state_file}: {r.reason}")
            self._last_persisted = self.engine.to_persisted_dict()
            return
        self._restoring = True
        try:
            self._republish_route()
        finally:
            self._restoring = False
        self._look_up_vertical_path(restoring=True)
        self._last_persisted = self.engine.to_persisted_dict()
        self.log.info(f"flightplan: restored plan '{self.engine.route_name}' from {self.state_file}")
        if self.engine.mode != "NONE":
            self._raim_auto("activation")

    def _maybe_persist(self):
        if not self._restore_done:
            return
        # The snapshot is taken inside the lock too, so the caller that
        # writes last also wrote the newest state.
        with self._restore_lock, self._persist_lock:
            snapshot = self.engine.to_persisted_dict()
            if snapshot == self._last_persisted:
                return
            tmp = self.state_file + ".tmp"
            try:
                with open(tmp, "w") as f:
                    json.dump(snapshot, f)
                os.replace(tmp, self.state_file)
                self._last_persisted = snapshot
            except Exception as e:
                self.log.error(f"flightplan: could not write {self.state_file}: {e}")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def run(self):
        self._raim_thread.start()
        deadline = time.time() + self.restore_delay
        while not self.getout and time.time() < deadline:
            time.sleep(0.05)
        if not self.getout:
            self._restore()
        while not self.getout:
            time.sleep(1.0)
            if self.getout:
                break
            self._run_update_cycle()
        self._maybe_persist()

    def stop(self):
        self.getout = True
        self._raim_wake.set()


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        self.thread = MainThread(self)

    def run(self):
        self.thread.start()

    def stop(self):
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(2.0)
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        return {
            "Route": self.thread.engine.route_name,
            "State": self.thread.engine.mode,
            "ActiveLeg": self.thread.engine.act_leg,
            "RAIM": self.thread.raim_status,
            "Vertical": self.thread.vertical_status,
            "Database": (
                "OK" if self.thread.state_range_gap is None
                else f"FPLSTATE {self.thread.state_range_gap}: OBS unavailable"
            ),
        }
