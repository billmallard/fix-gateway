# ADS-B traffic writer: GDL90 Heartbeat (0x00), Ownship (0x0A) and Traffic
# (0x14) reports into the TFC key block (config/database/traffic.yaml).
#
# The contract is pyEfis docs/fix_dynamic_list_spec.md section 4 (pyEfis
# #344, AER-4336); this implements it (AER-4579, BACKLOG P3a).  In short:
#
# - Slot commit.  Every update writes the slot's fields, then TFCkTGT last;
#   TFCkTGT is the slot's commit key and -1 means empty.  A slot is emptied
#   (TGT = -1, written first) before it is filled for another target, so a
#   reader never pairs one target's identity with another's fields (2.6).
# - Eviction runs on a monotonic deadline from tick(), which the plugin calls
#   on every socket timeout as well as after every datagram, so a target is
#   evicted after evict_s even when nothing arrives (2.7, 4.6).
# - A source with no Heartbeat for 3 s is failed: fail on TFCCOUNT and on
#   every occupied TGT, cleared by the next Heartbeat (4.7).
# - Ownship is removed by identity only -- the configured ownship_address and
#   the 0x0A report -- never by geometry (Bill's F6 ruling, 4.8).
#
# No threat logic: the source's own alert bit is passed through as TFCkALRT.
#
# The demo plugin (DEMO7) and the tfcnet plugin (TFCNET2, internet traffic)
# drive this same writer, so the slot rules have one home.  Its writes are
# the driving plugin's (database.py, SHARED_WRITER), and the block-level
# TFCSRC says which kind of source it is.
#
# Each source writes its own traffic source slot, TFS1 or TFS2, a whole copy
# of the TFC block (database/traffic_slots.yaml), and compute's traffic
# select copies one slot into the TFC block (TFCNET4, doc/traffic_source.md).
# A source's config names its slot, traffic_slot; the first source to open a
# slot holds it for the process.

import threading
import time

from fixgw import geo
from fixgw.plugins.stratux import gdl90

SHARED_WRITER = True  # database.py: a write here is the calling plugin's

EMPTY = -1
HEARTBEAT_TIMEOUT = 3.0
TICK_INTERVAL = 1.0
MAX_SLOTS = 1000  # bounds the TFCnTGT probe, far above any sane k

# TFCSRC: the kind of source writing the block (database/traffic.yaml).
SOURCE_RECEIVER = 1
SOURCE_INTERNET = 2

# Slot fields in write order; TGT is not here, it is always written last.
FIELDS = (
    "ADDR",
    "ATYP",
    "LAT",
    "LON",
    "ALT",
    "GS",
    "VS",
    "TRK",
    "TTYP",
    "EXTR",
    "AIR",
    "NIC",
    "NACP",
    "CAT",
    "CS",
    "ALRT",
    "EMRG",
)


def identity(report):
    return (report.atype << 24) | report.address


# (value, bad) for each field, from a decoded report.  A field the source marks
# unavailable is written as 0 with bad set; the display dashes it.
def field_values(r):
    return {
        "ADDR": (r.address, False),
        "ATYP": (r.atype, False),
        "LAT": (0.0 if r.pos_bad else r.lat, r.pos_bad),
        "LON": (0.0 if r.pos_bad else r.lon, r.pos_bad),
        "ALT": (0.0 if r.alt_bad else r.alt, r.alt_bad),
        "GS": (0.0 if r.gs_bad else r.gs, r.gs_bad),
        "VS": (0.0 if r.vs_bad else r.vs, r.vs_bad),
        "TRK": (0.0 if r.trk_bad else r.trk, r.trk_bad),
        "TTYP": (r.ttype, False),
        "EXTR": (r.extrapolated, False),
        "AIR": (r.airborne, False),
        "NIC": (r.nic, False),
        "NACP": (r.nacp, False),
        "CAT": (r.cat, False),
        "CS": (r.callsign, False),
        "ALRT": (r.alert, False),
        "EMRG": (r.emergency, False),
    }


# The 24-bit address from the plugin's ownship_address setting: hex, with or
# without 0x.  It must be a quoted string in the YAML -- an unquoted 123456
# loads as a decimal int and 0xA1B2C3 as a hex one, and the two cannot be told
# apart afterwards -- so anything else is refused, loudly, and only the 0x0A
# identity is used.
def parse_ownship_address(value, log):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        log.error(
            "ownship_address must be a quoted hex string, got {!r}; "
            "ignoring it".format(value)
        )
        return None
    try:
        address = int(value, 16)
    except ValueError:
        address = -1
    if not 0 <= address <= 0xFFFFFF:
        log.error("ownship_address {!r} is not a 24-bit hex address".format(value))
        return None
    return address


# Where the ownship address comes from (AER-5468, BACKLOG P3f): the stratux
# connection's own ownship_address when it is set, else the top-level
# ownship_address preference, which pyefis-data config-pull writes into
# preferences.yaml.custom from the configurator's aircraft profile.  A
# malformed connection value is refused, not passed over for the preference.
# Returns the address (or None) and where it came from, for the log.
def resolve_ownship_address(config, preferences, log):
    value, source = config.get("ownship_address"), "connection"
    if value is None or value == "":
        value, source = (preferences or {}).get("ownship_address"), "preferences"
    address = parse_ownship_address(value, log)
    return address, source if address is not None else None


# Traffic source slots (TFCNET4).  A slot key is the TFC block key with TFC
# dropped and TFS<n>_ put in front: TFC5TGT is TFS1_5TGT, TFCCOUNT TFS1_COUNT.
SLOTS = 2
BLOCK = "TFC"


def slot_prefix(n):
    return "TFS%d_" % n


def slot_key(n, key):
    """The slot ``n`` key for TFC block ``key``: ``TFS2_5TGT``, ``TFS2_COUNT``."""
    return slot_prefix(n) + key[len(BLOCK):]


def parse_slot(config, default):
    """The ``traffic_slot`` a plugin's config names, 1 to SLOTS.  Anything else
    is a config error, raised as ValueError naming the value."""
    value = config.get("traffic_slot", default)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= SLOTS:
        raise ValueError("traffic_slot must be 1 to %d, not %r" % (SLOTS, value))
    return value


# One source per traffic slot: two on one slot would be two writers of every
# key in it.  The plugins that write a slot claim it when they load, and a
# plugin whose claim is refused leaves its traffic off and says why.  Two
# instances of one plugin are one source, as they are one writer in the
# database's register.
_claims = {}  # slot -> {holder: source name}
_claims_lock = threading.Lock()


def claim(name, holder, slot):
    """Take traffic slot ``slot`` for ``holder``, a source named ``name``.
    None when it is taken, or the name of the other source that already
    holds it; the first to ask keeps it until it releases it."""
    with _claims_lock:
        held = _claims.setdefault(slot, {})
        for other in held.values():
            if other != name:
                return other
        held[holder] = name
        return None


def release(holder):
    """Give up every slot ``holder`` has."""
    with _claims_lock:
        for held in _claims.values():
            held.pop(holder, None)


def release_all():
    """Forget every claim: for tests, which open many sources in one
    process."""
    with _claims_lock:
        _claims.clear()


def open_slot(get_item, name, holder, slot):
    """Check traffic slot ``slot``'s keys and take it for ``holder``.  None
    when the plugin may write the slot; otherwise the reason it may not,
    naming the missing key or the holder, for the plugin to log."""
    for key in (slot_key(slot, "TFC1TGT"), slot_key(slot, "TFCCOUNT")):
        try:
            get_item(key)
        except KeyError:
            return ("the database has no %s (add database/traffic_slots.yaml, "
                    "TFCNET4); not writing traffic" % key)
    held = claim(name, holder, slot)
    if held is not None:
        return ("traffic slot %d is already %s's; not writing traffic (give "
                "this source another traffic_slot, 1 to %d)" % (slot, held, SLOTS))
    return None


class Slot(object):
    def __init__(self, n):
        self.n = n
        self.ident = EMPTY
        self.seen = 0.0  # monotonic time of the last report
        self.lat = None  # last valid position, for the block-full rule
        self.lon = None


class TrafficWriter(object):
    # heartbeat_timeout and liveness: how long the source may go without a
    # heartbeat() before it is failed, and what the log calls one.  An
    # internet source has no Heartbeat; its successful poll stands in.
    def __init__(
        self,
        get_item,
        log,
        evict_s=10.0,
        ownship_address=None,
        clock=None,
        heartbeat_timeout=HEARTBEAT_TIMEOUT,
        liveness="GDL90 Heartbeat",
        source=SOURCE_RECEIVER,
        slot=None,
    ):
        self.log = log
        self.clock = clock or time.monotonic
        self.evict_s = float(evict_s)
        self.heartbeat_timeout = float(heartbeat_timeout)
        self.liveness = liveness
        self.source = source
        # The keys it writes: traffic slot ``slot``'s (TFS<n>_), or with no
        # slot the TFC block's own, which only tests write.
        self.prefix = BLOCK if slot is None else slot_prefix(slot)
        try:
            get_item(self.prefix + "SRC")
            self.has_source_key = True
        except KeyError:  # an edited database from before TFCNET2
            self.has_source_key = False
        self.ownship_config = ownship_address
        self.ownship_report = None  # (atype, address) from the last 0x0A
        self._mismatch = None  # the disagreeing pair last logged
        self._get = get_item
        self.slots = []
        n = 1
        while n <= MAX_SLOTS:
            try:
                get_item("{}{}TGT".format(self.prefix, n))
            except KeyError:
                break
            self.slots.append(Slot(n))
            n += 1
        # Every slot written empty at start, so a select that moves to this
        # source finds no target slot it has never written.
        for slot in self.slots:
            self._item(slot.n, "TGT").set(EMPTY, bad=False, fail=False)
        self.by_ident = {}
        self.dropped = set()  # identities that got no slot since the last tick
        self.failed = False
        now = self.clock()
        self.last_heartbeat = now
        self.next_tick = now

    def _item(self, n, field):
        return self._get("{}{}{}".format(self.prefix, n, field))

    def _block(self, field):
        return self._get(self.prefix + field)

    # -- input ---------------------------------------------------------------

    def handle(self, msg):
        if not msg:
            return
        if msg[0] == gdl90.HEARTBEAT and len(msg) == 7:
            self.heartbeat()
        elif msg[0] == gdl90.OWNSHIP:
            r = gdl90.parse_report(msg)
            if r is not None:
                self.ownship(r)
        elif msg[0] == gdl90.TRAFFIC:
            r = gdl90.parse_report(msg)
            if r is not None:
                self.report(r)

    def heartbeat(self):
        self.last_heartbeat = self.clock()
        if self.failed:
            self._set_failed(False)

    def ownship(self, r):
        if self.ownship_report == (r.atype, r.address):
            return
        self.ownship_report = (r.atype, r.address)
        self._check_mismatch()
        # A target slotted before its identity was known to be ours goes now,
        # not evict_s later.
        for slot in self.slots:
            if slot.ident != EMPTY and self.is_ownship(
                slot.ident >> 24, slot.ident & 0xFFFFFF
            ):
                self._evict(slot)

    def _check_mismatch(self):
        pair = None
        if self.ownship_config is not None and self.ownship_report is not None:
            atype, address = self.ownship_report
            if atype in (0, 2) and address != self.ownship_config:
                pair = (self.ownship_config, address)
        if pair is not None and pair != self._mismatch:
            self.log.warning(
                "ownship_address {:06X} disagrees with the receiver's ownship "
                "report {:06X}; filtering both".format(*pair)
            )
        self._mismatch = pair

    def is_ownship(self, atype, address):
        icao = set()
        if self.ownship_config is not None:
            icao.add(self.ownship_config)
        if self.ownship_report is not None:
            own_type, own = self.ownship_report
            if own_type in (0, 2):
                icao.add(own)
            elif own_type == 1 and atype == 1 and address == own:
                return True
        return atype in (0, 2) and address in icao

    def report(self, r):
        if self.is_ownship(r.atype, r.address):
            return
        ident = identity(r)
        now = self.clock()
        slot = self.by_ident.get(ident)
        if slot is None:
            slot = self._allocate(r)
            if slot is None:
                self.dropped.add(ident)
                return
        slot.seen = now
        if r.pos_bad:
            slot.lat = slot.lon = None
        else:
            slot.lat, slot.lon = r.lat, r.lon
        self._fill(slot, ident, r)

    # -- slots ---------------------------------------------------------------

    def _allocate(self, r):
        for slot in self.slots:
            if slot.ident == EMPTY:
                return slot
        # Block full: keep the nearest (G§2.3).  Needs a valid ownship
        # position and a valid newcomer position; otherwise first come, first
        # kept.  An occupied slot with no valid position counts as farthest.
        here = self._ownship_position()
        if here is None or r.pos_bad:
            return None
        new = geo.distance_nm(here[0], here[1], r.lat, r.lon)
        far, far_d = None, -1.0
        for slot in self.slots:
            d = (
                float("inf")
                if slot.lat is None
                else geo.distance_nm(here[0], here[1], slot.lat, slot.lon)
            )
            if d > far_d:
                far, far_d = slot, d
        if new >= far_d:
            return None
        self._evict(far)
        return far

    def _ownship_position(self):
        try:
            lat = self._get("LAT").value
            lon = self._get("LONG").value
        except KeyError:
            return None
        for v in (lat, lon):
            if v[2] or v[3] or v[4]:  # old, bad, fail
                return None
        return lat[0], lon[0]

    def _fill(self, slot, ident, r):
        for field, (value, bad) in field_values(r).items():
            self._item(slot.n, field).set(value, bad=bad)
        # The commit, last.  Rewritten on every report so its age is the
        # slot's age.
        self._item(slot.n, "TGT").set(ident, bad=False, fail=self.failed)
        slot.ident = ident
        self.by_ident[ident] = slot

    def _evict(self, slot):
        # TGT first; the fields are left alone and mean nothing while it is -1.
        self._item(slot.n, "TGT").set(EMPTY, bad=False, fail=False)
        del self.by_ident[slot.ident]
        slot.ident = EMPTY
        slot.lat = slot.lon = None

    def _set_failed(self, failed):
        self.failed = failed
        for slot in self.slots:
            if slot.ident != EMPTY:
                # The flag only: a write would refresh TGT's age and hide a
                # stale slot.
                self._item(slot.n, "TGT").fail = failed
        self._block("COUNT").fail = failed

    # -- periodic ------------------------------------------------------------

    def tick(self):
        now = self.clock()
        if now < self.next_tick:
            return
        self.next_tick = now + TICK_INTERVAL
        if not self.failed and now - self.last_heartbeat > self.heartbeat_timeout:
            self.log.warning(
                "no {} for {:.0f} s; traffic source failed".format(
                    self.liveness, now - self.last_heartbeat
                )
            )
            self._set_failed(True)
        for slot in self.slots:
            if slot.ident != EMPTY and now - slot.seen >= self.evict_s:
                self._evict(slot)
        count = sum(1 for slot in self.slots if slot.ident != EMPTY)
        self._block("COUNT").set(count, bad=False, fail=self.failed)
        self._block("DROP").set(len(self.dropped), bad=False, fail=False)
        self.dropped = set()
        if self.has_source_key:
            self._block("SRC").set(self.source, bad=False, fail=False)
