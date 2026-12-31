import ipaddress
import threading
import time
from collections import OrderedDict
import fixgw.plugin as plugin
from fixgw import airdata, position
from fixgw.plugins.stratux import fisb, gdl90, nexrad
from fixgw.plugins.stratux.ownship import OwnshipWriter, SlotWriter
from fixgw.plugins.stratux.status import StatusPoller
from fixgw.plugins.stratux import traffic
from fixgw.plugins.stratux.traffic import TrafficWriter, resolve_ownship_address
from fixgw.plugins.stratux import weather
from fixgw.plugins.stratux.weather import WeatherStore
import socket
import struct
import math

# The receive timeout paces the traffic writer's once-a-second tick when no
# datagrams arrive (eviction and liveness must not wait for input).
RECV_TIMEOUT = 0.25

# How often the count of datagrams dropped by the source filter is logged.
DROP_REPORT_S = 60.0

# How often aged-out FIS-B products are purged and the counts refreshed.
FISB_TICK_S = 1.0

# The invalid values of the AHRS (0x4C) message's signed fields and of its
# unsigned pressure altitude field.
AHRS_INVALID = 0x7FFF
PALT_INVALID = 0xFFFF


def parse_source(value, log):
    """The sender address the plugin accepts, or None to accept any.

    A value that is set but is not an IPv4 address (the socket is IPv4) must
    not open the filter: it returns a filter that matches no sender, so
    attitude goes stale and the error is in the log.
    """
    if value is None or str(value).strip() == "":
        return None
    try:
        return str(ipaddress.IPv4Address(str(value).strip()))
    except ValueError:
        log.error(
            "source: %r is not an IPv4 address; dropping every datagram" % (value,)
        )
        return ""


class MainThread(threading.Thread):
    poller = None
    slot = None

    def __init__(self, parent):
        super(MainThread, self).__init__()
        print("running stratux plugin")
        self.getout = False  # indicator for when to stop
        self.parent = parent  # parent plugin object
        self.log = parent.log  # simplifies logging
        config = getattr(parent, "config", None) or {}

        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind((config.get("host", ""), int(config.get("port", 4000))))
        self.s.settimeout(RECV_TIMEOUT)

        # AHRS over Wi-Fi is a network input to the attitude display: with
        # source set, only that sender is decoded.
        self.source = parse_source(config.get("source"), self.log)
        self.dropped = 0
        self.dropped_reported = 0
        self.drop_senders = set()
        self.drop_report_at = time.monotonic() + DROP_REPORT_S

        # The receiver's own position, integrity and geometric altitude, in
        # the STX block (database/stratux.yaml).  An older edited database
        # has no STX block: say so once and write none of it.
        self.ownship = None
        if config.get("ownship", True):
            try:
                self.ownship = OwnshipWriter(parent.db_get_item)
            except KeyError as e:
                self.log.error(
                    "ownship: true but the database has no %s "
                    "(database/stratux.yaml); not writing ownship keys" % e
                )

        # The same fix into a position slot, when the config names one
        # (STXPOS1): compute's position select takes it like any receiver's.
        if config.get("position_slot") is not None:
            self.slot = self.slot_writer(config)

        self.traffic = None
        if config.get("traffic", True):
            self.traffic = self.traffic_writer(config)

        # Receiver health from its JSON status feed, polled only from the
        # source address (GDL4).
        if config.get("status", True) and self.source:
            try:
                self.poller = StatusPoller(
                    parent.db_get_item, self.log, self.source, parent.status
                )
            except KeyError:
                self.log.error(
                    "status: true but the database has no STX block "
                    "(database/stratux.yaml); not polling receiver status"
                )
        elif config.get("status", True):
            self.log.info("status: no source address, receiver status not polled")

        # FIS-B text weather from the 0x07 Uplink message, held in a store
        # rather than FIX keys (AER-5651), and the NEXRAD mosaic (AER-5937).
        # The receive time is this host's UTC clock: the message carries none.
        self.weather = None
        self.nexrad = None
        self.wall_clock = time.time
        self.fisb_tick_at = 0.0
        if config.get("fisb", False):
            self.weather = WeatherStore(self.log)
            self.nexrad = nexrad.Mosaic(self.log)

    def slot_writer(self, config):
        """The writer of this receiver's position slot, or None when the slot
        is misnamed, the database has none, or another source holds it.  The
        rest of the plugin runs either way."""
        try:
            n = position.parse_slot(config)
        except ValueError as e:
            self.log.error("position: %s; not writing a position slot" % e)
            self.parent.status["Position"] = "off: bad position_slot"
            return None
        refused = position.open_slot(self.parent, "stratux", n, self)
        if refused is not None:
            self.log.error(refused)
            self.parent.status["Position"] = "off: " + refused.split(";")[0]
            return None
        self.parent.status["Position"] = "slot %d" % n
        return SlotWriter(self.parent.db_write, n)

    def traffic_writer(self, config):
        """The writer of this receiver's traffic source slot (TFCNET4), or
        None when the slot is misnamed, the database has none, or another
        traffic source holds it."""
        try:
            slot = traffic.parse_slot(config, 1)
        except ValueError as e:
            self.log.error("traffic: %s; not writing traffic" % e)
            self.parent.status["Traffic"] = "off: bad traffic_slot"
            return None
        refused = traffic.open_slot(self.parent.db_get_item, "stratux", self, slot)
        if refused is not None:
            # The rest of the plugin runs.
            self.log.error("traffic: " + refused)
            self.parent.status["Traffic"] = "off: " + refused.split(";")[0]
            return None
        self.parent.status["Traffic"] = "slot %d" % slot
        address, source = resolve_ownship_address(config, plugin.preferences, self.log)
        if address is None:
            self.log.info("traffic: ownship_address unset")
        else:
            self.log.info("traffic: ownship_address {:06X} ({})".format(address, source))
        return TrafficWriter(
            self.parent.db_get_item,
            self.log,
            evict_s=config.get("evict_s", 10),
            ownship_address=address,
            slot=slot,
        )

    def run(self):
        if self.poller is not None:
            self.poller.start()
        if self.weather is not None:
            held = weather.register(self.weather)
            if held is not None:
                # One weather source per installation (WXNET1): FIS-B stays
                # off, and the rest of the plugin runs.
                self.log.error(
                    "fisb: true, but a %r weather source is already running; "
                    "not decoding FIS-B (one weather source per installation: "
                    "turn the other off)" % held
                )
                self.parent.status["FIS-B"] = "off: %s weather source running" % held
                self.weather = None
                self.nexrad = None
            else:
                nexrad.register(self.nexrad)

        while not self.getout:
            try:
                datagram, adr = self.s.recvfrom(8192)
            except socket.timeout:
                datagram = b""
            else:
                if not self.accept(adr):
                    datagram = b""
            self.report_drops()
            for msg in gdl90.decode_datagram(datagram):
                self.dispatch(msg)
            if self.traffic is not None:
                self.traffic.tick()
            self.fisb_tick()

        if self.weather is not None:
            weather.unregister(self.weather)
            nexrad.unregister(self.nexrad)
        if self.poller is not None:
            self.poller.stop()
        traffic.release(self)
        if self.slot is not None:
            position.release_slot(self.slot.slot, self)
        self.s.close()
        self.running = False

    def accept(self, adr):
        if self.source is None or adr[0] == self.source:
            return True
        self.dropped += 1
        self.parent.status["Dropped datagrams"] = self.dropped
        if adr[0] not in self.drop_senders and len(self.drop_senders) < 16:
            self.drop_senders.add(adr[0])
            self.log.warning(
                "dropping GDL90 from %s: source is %s"
                % (adr[0], self.source or "invalid")
            )
        return False

    def fisb_tick(self):
        if self.weather is None:
            return
        tick = time.monotonic()
        if tick < self.fisb_tick_at:
            return
        self.fisb_tick_at = tick + FISB_TICK_S
        now = self.wall_clock()
        self.weather.purge(now)
        kinds = self.weather.kind_counts()
        states = [s for _p, s in self.weather.products(now)]
        self.parent.status["FIS-B uplinks"] = self.weather.counts["uplinks"]
        self.parent.status["FIS-B products"] = sum(kinds.values())
        self.parent.status["FIS-B current"] = states.count(weather.CURRENT)
        self.parent.status["FIS-B by kind"] = ", ".join(
            "%s %d" % kv for kv in sorted(kinds.items())
        )
        self.nexrad.purge(now)
        blocks = self.nexrad.product_counts()
        self.parent.status["NEXRAD blocks"] = ", ".join(
            "%s %d" % (name, blocks.get(name, 0))
            for name in (nexrad.PRODUCT_NAMES[p] for p in nexrad.PRODUCTS)
        )
        if self.nexrad.refused:
            self.parent.status["NEXRAD refused"] = ", ".join(
                "%s %d" % kv for kv in sorted(self.nexrad.refused.items())
            )

    def report_drops(self):
        now = time.monotonic()
        if now < self.drop_report_at:
            return
        self.drop_report_at = now + DROP_REPORT_S
        if self.dropped != self.dropped_reported:
            self.log.warning(
                "dropped %d GDL90 datagrams not from %s (%d in the last %.0f s)"
                % (
                    self.dropped,
                    self.source or "a valid source",
                    self.dropped - self.dropped_reported,
                    DROP_REPORT_S,
                )
            )
            self.dropped_reported = self.dropped

    def dispatch(self, msg):
        if len(msg) < 1:
            return

        if msg[0] == 0x4C and len(msg) >= 22:
            # A field Stratux cannot fill arrives as its invalid value: every
            # attitude field without a GPS fix, altitude and VS without a
            # baro reading (makeAHRSGDL90Report in stratux main/gps.go).  An
            # invalid field is not written, so its key goes stale instead of
            # reading roll 3276.7.
            roll, pitch, heading, slipskid = struct.unpack(">4h", msg[4:12])
            palt = struct.unpack(">H", msg[18:20])[0]
            vs = struct.unpack(">h", msg[20:22])[0]

            if pitch != AHRS_INVALID:
                self.parent.db_write("PITCH", pitch / 10.0)
            if roll != AHRS_INVALID:
                self.parent.db_write("ROLL", roll / 10.0)
            if heading != AHRS_INVALID:
                self.parent.db_write("HEAD", heading / 10.0)
            if slipskid != AHRS_INVALID:
                self.parent.db_write("ALAT", -math.sin(slipskid / 10.0 * math.pi / 180))
            # Pressure altitude, unsigned, plus 5000 ft: Stratux packs
            # uint16(alt + 5000.5), and the cast truncates.  It is read
            # against 29.92 (the BMP's BaroPressureAltitude), and ALT is
            # read at BARO (ALTDATUM1).
            if palt != PALT_INVALID:
                self.write_altitude(palt - 5000)
            if vs != AHRS_INVALID:
                self.parent.db_write("VS", vs)
        # The ownship report's ground speed goes to STXGS with the rest of
        # the report (ownship.py), never to GS: GS is the position select's,
        # copied from one position source's slot (SRC5a, fix-gateway#313),
        # which with position_slot set may be this receiver's.
        elif msg[0] == fisb.UPLINK and self.weather is not None:
            uplink = fisb.parse_uplink_message(msg)
            if uplink is not None:
                rx = self.wall_clock()
                self.weather.ingest(uplink, rx)
                self.nexrad.ingest(uplink, rx)

        if self.ownship is not None:
            self.ownship.handle(msg)
        if self.slot is not None:
            self.slot.handle(msg)
        if self.traffic is not None:
            self.traffic.handle(msg)

    def write_altitude(self, palt):
        try:
            baro = self.parent.db_read("BARO")
        except KeyError:
            baro = None
        alt, bad = airdata.altitude_at_baro(palt, airdata.STANDARD_INHG, baro)
        # set() leaves ALT's annunciate bit alone; a 4-tuple write would
        # clear it on every message.
        self.parent.db_get_item("ALT").set(alt, bad=bad, fail=False)

    def stop(self):
        self.getout = True
        if self.poller is not None:
            self.poller.stop()


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        self.status = OrderedDict()
        self.thread = MainThread(self)

    def run(self):

        self.thread.start()

    def stop(self):
        self.thread.stop()
        if self.thread.is_alive():
            self.thread.join(1.0)
        if self.thread.is_alive():
            raise plugin.PluginFail

    def get_status(self):
        return self.status
