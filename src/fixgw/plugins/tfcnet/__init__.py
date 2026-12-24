# tfcnet: traffic from the internet into a traffic source slot (TFCNET2,
# AER-8760, CAP-401).
#
# Polls a readsb v2 aggregator round ownship's position -- adsb.fi by
# default, adsb.lol the second provider (Bill's TFCNET5 ruling, 2026-12-22)
# -- and writes what it hears through the stratux plugin's own TrafficWriter,
# so the slot rules, eviction, nearest-kept and the ownship filter are the
# ones a receiver drives.  Only the field mapping (readsb.py), the polling
# and the dead reckoning are new: doc/internet_traffic_spike.md sections 0
# and 4, and doc/plugins/tfcnet.md.
#
# - Dead reckoning.  Once a second every target whose newest position is no
#   older than dr_max_s (6 s) is reported, projected to that moment along
#   its true track at its ground speed; a projection past 1 s sets TFCkEXTR.
#   A target with nothing fresher stops being reported, reads old 3 s later
#   (tol) and goes at evict_s.
# - Liveness.  There is no GDL90 Heartbeat: a successful poll stands in for
#   one, and three missed polls plus 1 s fail TFCCOUNT and every occupied
#   TGT (spec 4.7).  The poll runs on its own thread, so a slow server holds
#   up the next poll, never the once-a-second writes.
# - It writes its own traffic source slot, TFS2 by default (traffic_slot),
#   and compute's traffic select draws it while no receiver slot is live
#   (TFCNET4, doc/traffic_source.md).  Its slot's SRC is 2, internet, which
#   the select copies to TFCSRC while it draws this slot.
# - One source per slot: this plugin claims its slot when it loads, and
#   stays off, saying why, when another source holds it.
#
# Ships off.  adsb.fi's terms are personal, non-commercial use, with a
# citation and link (https://adsb.fi): the pilot turns this on.

import json
import queue
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict

import fixgw.plugin as plugin
from fixgw.plugins.stratux import traffic
from fixgw.plugins.stratux.traffic import TrafficWriter, resolve_ownship_address
from fixgw.plugins.tfcnet import readsb

# The client name every request sends: the software, nothing about the
# installation.
USER_AGENT = "fix-gateway-tfcnet"

# Each provider's point query, the header its key goes in, and its poll
# period and floor, keyless and keyed, in seconds (spike section 2):
# adsb.fi allows 1 request a second with no key; adsb.lol 500 a day per IP
# with no key (one every 173 s) and 7,200 a day on a feeder key (12 s).
PROVIDERS = {
    "adsb.fi": {
        "url": "https://opendata.adsb.fi/api/v3/lat/{lat:.4f}/lon/{lon:.4f}/dist/{nm}",
        "key_header": None,
        "period_s": (2.0, 2.0),
        "floor_s": (1.0, 1.0),
    },
    "adsb.lol": {
        "url": "https://api.adsb.lol/v2/point/{lat:.4f}/{lon:.4f}/{nm}",
        "key_header": "x-api-key",
        "period_s": (173.0, 12.0),
        "floor_s": (173.0, 12.0),
    },
}
DEFAULT_PROVIDER = "adsb.fi"
CUSTOM_FLOOR_S = 1.0

# Both providers answer a radius up to 250 nm.
MAX_RADIUS_NM = 250

TICK_S = 0.25  # the worker's pace: results, the centre, the writer's tick
REPORT_S = 1.0  # targets are re-reported, dead-reckoned, once a second

# The provider's clock against ours.  A snapshot is under a second old on
# arrival (spike section 3); a difference outside this window is a clock
# that is not set, and the snapshot's age is then taken as 0.
SKEW_WINDOW_S = (-2.0, 30.0)

MAX_RETRY_AFTER_S = 600.0


class FetchError(Exception):
    def __init__(self, why, retry_after=None):
        super(FetchError, self).__init__(why)
        self.retry_after = retry_after


def _retry_after(headers):
    try:
        v = float(headers.get("Retry-After"))
    except (TypeError, ValueError):
        return None
    return min(max(v, 0.0), MAX_RETRY_AFTER_S)


class Fetcher(object):
    """GET a URL and decode its JSON body; anything else raises FetchError."""

    def __init__(self, timeout_s, headers=None, opener=None):
        self.timeout_s = timeout_s
        self.headers = dict(headers or {})
        self.headers["User-Agent"] = USER_AGENT
        self.opener = opener or urllib.request.urlopen

    def __call__(self, url):
        request = urllib.request.Request(url, headers=self.headers)
        try:
            with self.opener(request, timeout=self.timeout_s) as response:
                body = response.read()
        except urllib.error.HTTPError as e:
            raise FetchError("HTTP %d" % e.code, _retry_after(e.headers or {}))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise FetchError(str(getattr(e, "reason", e)))
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise FetchError("not JSON: %s" % e)


def _number(config, name, default, log, lo=None):
    value = config.get(name, default)
    try:
        value = float(value)
    except (TypeError, ValueError):
        log.error("%s: %r is not a number; using %g" % (name, value, default))
        value = float(default)
    if lo is not None and value < lo:
        log.error("%s: %g is below %g; using %g" % (name, value, lo, default))
        value = float(default)
    return value


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        config = config or {}
        self.status = OrderedDict()
        self.monotonic = time.monotonic
        self.wall_clock = time.time
        self.results = queue.Queue()
        self.centre = None  # (lat, lon) for the next poll, from LAT/LONG
        self.centre_lock = threading.Lock()
        self.targets = {}  # identity -> readsb.Target, the newest position
        self.next_report = 0.0
        self.polls = self.failures = 0
        self.failing = False
        self.skew_logged = False
        self.no_position_logged = False
        self.last_aircraft = 0
        self.reported = 0
        self.poller = None
        self.writer = None
        self.url = None
        self.slot = None

        if not self._setup(config):
            return
        refused = traffic.open_slot(self.db_get_item, "tfcnet", self, self.slot)
        if refused is not None:
            self.log.error(refused.replace("not writing traffic", "not polling"))
            self.status["State"] = "off: " + refused.split(";")[0]
            return
        address, source = resolve_ownship_address(config, plugin.preferences, self.log)
        if address is None:
            # No 0x0A ownship report comes from the internet: the configured
            # address is the only identity (spike section 7).
            self.log.warning(
                "ownship_address unset: our own aircraft is shown as traffic "
                "(set ownship_address, or the configurator's registration)"
            )
        else:
            self.log.info("ownship_address {:06X} ({})".format(address, source))
        self.writer = TrafficWriter(
            self.db_get_item,
            self.log,
            evict_s=self.evict_s,
            ownship_address=address,
            clock=lambda: self.monotonic(),
            # three missed polls and a second (spike section 4)
            heartbeat_timeout=3 * self.period_s + 1.0,
            liveness="successful traffic poll",
            source=traffic.SOURCE_INTERNET,
            slot=self.slot,
        )
        self.status["State"] = "polling"

    # -- configuration ------------------------------------------------------

    def _setup(self, config):
        """Read the configuration; False when the plugin cannot run."""
        log = self.log
        try:
            self.slot = traffic.parse_slot(config, 2)
        except ValueError as e:
            log.error("%s; not polling" % e)
            self.status["State"] = "off: bad traffic_slot"
            return False
        self.status["Slot"] = self.slot
        key = str(config.get("api_key") or "").strip()
        url = str(config.get("url") or "").strip()
        name = str(config.get("provider") or DEFAULT_PROVIDER).strip()
        if url:
            self.provider = "custom"
            header = str(config.get("api_key_header") or "x-api-key").strip()
            default_s, floor_s = 2.0, CUSTOM_FLOOR_S
        else:
            if name not in PROVIDERS:
                log.error(
                    "provider: %r is not one of %s; not polling"
                    % (name, ", ".join(sorted(PROVIDERS)))
                )
                self.status["State"] = "off: unknown provider %s" % name
                return False
            p = PROVIDERS[name]
            self.provider, url, header = name, p["url"], p["key_header"]
            if key and header is None:
                log.warning("api_key: %s takes no key; not sending it" % name)
                key = ""
            default_s, floor_s = p["period_s"][bool(key)], p["floor_s"][bool(key)]
        try:
            url.format(lat=0.0, lon=0.0, nm=1)
        except (KeyError, IndexError, ValueError) as e:
            log.error("url: %r does not format with {lat} {lon} {nm} (%s); not polling" % (url, e))
            self.status["State"] = "off: bad url"
            return False
        self.url = url
        self.period_s = _number(config, "period_s", default_s, log)
        if self.period_s < floor_s:
            log.warning(
                "period_s: %g is faster than %s allows%s; using %g"
                % (self.period_s, self.provider, "" if key else " without a key", floor_s)
            )
            self.period_s = floor_s
        radius = int(_number(config, "radius_nm", 40, log, lo=1))
        if radius > MAX_RADIUS_NM:
            log.warning("radius_nm: %d is past the providers' %d; using %d"
                        % (radius, MAX_RADIUS_NM, MAX_RADIUS_NM))
            radius = MAX_RADIUS_NM
        self.radius_nm = radius
        self.timeout_s = _number(config, "timeout_s", 5, log, lo=0.1)
        self.dr_max_s = _number(config, "dr_max_s", 6, log, lo=0)
        self.evict_s = _number(config, "evict_s", 10, log, lo=0)
        headers = {header: key} if key and header else {}
        self.fetch = Fetcher(self.timeout_s, headers)
        self.status["Provider"] = self.provider
        self.status["Poll period s"] = self.period_s
        self.status["Radius nm"] = self.radius_nm
        return True

    # -- the worker ---------------------------------------------------------

    def worker_setup(self):
        if self.writer is None:
            return
        self.poller = threading.Thread(
            target=self._poll_loop, name="fixgw.%s.poll" % self.name, daemon=True
        )
        self.poller.start()

    def loop_body(self):
        if self.writer is not None:
            self.step()
        self.stopping.wait(TICK_S)

    def stop(self):
        try:
            super(Plugin, self).stop()
        finally:
            traffic.release(self)

    def get_status(self):
        return self.status

    # -- the poll thread ----------------------------------------------------

    def _poll_loop(self):
        while not self.stopping.is_set():
            start = self.monotonic()
            wait = self.poll_once()
            self.stopping.wait(max(0.0, start + wait - self.monotonic()))

    def poll_once(self):
        """One request round the current centre, its outcome on the results
        queue.  Returns the seconds from its start to the next one."""
        with self.centre_lock:
            centre = self.centre
        if centre is None:
            return self.period_s  # nothing to poll round; liveness fails
        url = self.url.format(lat=centre[0], lon=centre[1], nm=self.radius_nm)
        try:
            body = self.fetch(url)
        except FetchError as e:
            self.results.put((self.monotonic(), self.wall_clock(), None, e))
            return max(self.period_s, e.retry_after or 0.0)
        self.results.put((self.monotonic(), self.wall_clock(), body, None))
        return self.period_s

    # -- one worker pass ----------------------------------------------------

    def step(self):
        """Take the polls that arrived, set the next poll's centre, report
        the targets once a second and tick the writer."""
        while True:
            try:
                rx, rx_wall, body, error = self.results.get_nowait()
            except queue.Empty:
                break
            self.polls += 1
            if error is None:
                try:
                    self.ingest(body, rx, rx_wall)
                except ValueError as e:
                    error = FetchError("unreadable: %s" % e)
            if error is None:
                self.writer.heartbeat()
                if self.failing:
                    self.log.info("polling %s again" % self.provider)
                self.failing = False
                self.status["Last good poll"] = time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(rx_wall)
                )
            else:
                self.failures += 1
                if not self.failing:
                    self.log.warning("poll of %s failed (%s)" % (self.provider, error))
                self.failing = True
        self._centre()
        now = self.monotonic()
        if now >= self.next_report:
            self.next_report = now + REPORT_S
            self.report(now)
        self.writer.tick()
        self.status["Polls"] = self.polls
        self.status["Failed polls"] = self.failures
        self.status["Aircraft in last poll"] = self.last_aircraft
        self.status["Targets reported"] = self.reported

    def ingest(self, body, rx, rx_wall):
        """The aircraft of one response, each with its position's time on
        the monotonic clock: received at rx, less the snapshot's age and the
        position's age in the snapshot (readsb seen_pos)."""
        server_now, aircraft = readsb.parse_response(body)
        snapshot_age = rx_wall - server_now
        if not SKEW_WINDOW_S[0] <= snapshot_age <= SKEW_WINDOW_S[1]:
            if not self.skew_logged:
                self.log.warning(
                    "this host's clock is %+.0f s from %s's; position ages "
                    "are taken from the provider's alone until it is set"
                    % (snapshot_age, self.provider)
                )
                self.skew_logged = True
            snapshot_age = 0.0
        snapshot_age = max(0.0, snapshot_age)
        self.last_aircraft = len(aircraft)
        for a in aircraft:
            t = readsb.parse_aircraft(a)
            if t is None:
                continue
            t.pos_time = rx - snapshot_age - t.seen_pos
            ident = traffic.identity(t)
            held = self.targets.get(ident)
            if held is None or t.pos_time > held.pos_time:
                self.targets[ident] = t

    def report(self, now):
        """Every target with a position no older than dr_max_s, projected to
        now; the rest are forgotten."""
        self.reported = 0
        for ident, t in list(self.targets.items()):
            if now - t.pos_time > self.dr_max_s:
                del self.targets[ident]
                continue
            self.writer.report(t.report(now))
            self.reported += 1

    def _centre(self):
        """The next poll's centre: ownship's position while it is valid."""
        centre = None
        try:
            lat, lon = self.db_get_item("LAT").value, self.db_get_item("LONG").value
        except KeyError:
            lat = lon = None
        if lat is not None and not any(lat[2:5]) and not any(lon[2:5]):
            centre = (lat[0], lon[0])
        with self.centre_lock:
            self.centre = centre
        if centre is None and not self.no_position_logged:
            self.log.warning("no valid ownship position (LAT/LONG); not polling until there is one")
            self.status["State"] = "waiting for a position"
        elif centre is not None and self.no_position_logged:
            self.status["State"] = "polling"
        self.no_position_logged = centre is None
