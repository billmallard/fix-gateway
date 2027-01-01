# wx_online: weather from the internet into the gateway's weather stores
# (WXNET1).
#
# FIS-B rebroadcasts National Weather Service products, and the same products
# are public online.  This plugin fetches them and fills the same stores the
# stratux plugin fills from a 978 MHz receiver: a weather.WeatherStore of
# text products (METAR, SPECI, TAF, PIREP, AIRMET, SIGMET) and a
# nexrad.Mosaic, answered by netfix's @xweather, @xstations and @xnexrad with
# "source":"internet".  It writes no FIX key.
#
# Sources, rates and why: doc/plugins/wx_online.md.  Each feed is fetched no
# faster than its product updates, once per cycle, with a generic client
# name.  A failed fetch is tried again after 15, 30 and 60 s while that
# stays inside the feed's period (WXNET3), and keeps what is held, which ages
# out by the products' own times: with no network the display shows its
# stale and not-updated states, never old data as current.
#
# One weather source per installation, as for traffic: while a stratux plugin
# with fisb: true has its store registered, this plugin logs why and stays
# idle, and the stratux plugin does the same the other way round.

import errno
import http.client
import socket
import time
import urllib.error
import urllib.request
import zlib
from collections import OrderedDict

import fixgw.plugin as plugin
from fixgw.plugins.stratux import nexrad, weather
from fixgw.plugins.wx_online import awc, radar

# The client name every request sends: the software, nothing about the
# installation.
USER_AGENT = "fix-gateway-wx_online"

# Shortest period per feed, in seconds: the cache files are rebuilt every
# minute and the radar image every 5 minutes.  A configured period below
# its floor is raised to it.
FLOOR_S = {"metar": 60, "taf": 60, "pirep": 60, "advisory": 60, "radar": 300}
DEFAULT_S = {"metar": 300, "taf": 600, "pirep": 300, "advisory": 300, "radar": 300}

# The default area for station products: the United States and its
# neighbours, about 3,100 METAR stations.
DEFAULT_BOX = "18,-180,72,-60"

# After a failed try, the next tries wait these many seconds, each only if
# it starts inside the period the failed cycle began (WXNET3).  A server
# that ignores one new connection then costs seconds, not a whole period.
RETRY_S = (15, 30, 60)

TICK_S = 1.0
READ_CHUNK = 65536

# Connect errors that mean this host has no route for the address family,
# not that the server failed to answer.
NO_ROUTE = (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT)


class FetchError(Exception):
    pass


class ConnectError(OSError):
    """Every address of a host failed to connect.  The message leads with
    the error of an address that has a route, so an IPv4 server that did
    not answer reads as timed out, never as the IPv6 attempt's "Network is
    unreachable", and then lists each address tried."""

    def __init__(self, tried):
        self.tried = tried  # [(address, error)], in the order tried
        routed = [e for _a, e in tried if getattr(e, "errno", None) not in NO_ROUTE]
        lead = (routed or [e for _a, e in tried] or ["no address"])[0]
        super().__init__("%s (tried %s)" % (
            _why(lead), "; ".join("%s: %s" % (a, _why(e)) for a, e in tried)))


def _why(e):
    if isinstance(e, TimeoutError):
        return "timed out"
    return str(e)


def connect(address, timeout=None, source_address=None, resolve=None, new_socket=None):
    """socket.create_connection, but a failure raises ConnectError with
    every address's error, where create_connection keeps only the last."""
    resolve = resolve or socket.getaddrinfo
    new_socket = new_socket or socket.socket
    host, port = address
    tried = []
    for family, kind, proto, _name, sockaddr in resolve(host, port, 0, socket.SOCK_STREAM):
        sock = None
        try:
            sock = new_socket(family, kind, proto)
            if timeout is not None:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            return sock
        except OSError as e:
            if sock is not None:
                sock.close()
            tried.append((sockaddr[0], e))
    raise ConnectError(tried)


class _HTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = lambda *a: connect(*a)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConnection, req, context=self._context)


def _urlopen(request, timeout):
    return urllib.request.build_opener(_HTTPSHandler()).open(request, timeout=timeout)


class Fetcher:
    """HTTP GET with the generic client name, a timeout, conditional
    requests (ETag and Last-Modified) and gunzip of the cache files.

    get() returns the body, or None when the server says it has not changed
    since the last body for that URL; anything else raises FetchError.
    stopping is an Event that aborts a long download between chunks.
    """

    def __init__(self, timeout_s=10.0, stopping=None, opener=None):
        self.timeout_s = timeout_s
        self.stopping = stopping
        self.opener = opener or _urlopen
        self.validators = {}

    def get(self, url, conditional=True):
        headers = {"User-Agent": USER_AGENT}
        held = self.validators.get(url) if conditional else None
        if held:
            if held.get("etag"):
                headers["If-None-Match"] = held["etag"]
            if held.get("modified"):
                headers["If-Modified-Since"] = held["modified"]
        request = urllib.request.Request(url, headers=headers)
        try:
            with self.opener(request, timeout=self.timeout_s) as response:
                chunks = []
                while True:
                    if self.stopping is not None and self.stopping.is_set():
                        raise FetchError("stopped")
                    chunk = response.read(READ_CHUNK)
                    if not chunk:
                        break
                    chunks.append(chunk)
                body = b"".join(chunks)
                info = response.headers
                if conditional:
                    self.validators[url] = {
                        "etag": info.get("ETag"),
                        "modified": info.get("Last-Modified"),
                    }
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None
            raise FetchError("HTTP %d" % e.code)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise FetchError(str(getattr(e, "reason", e)))
        if url.endswith(".gz"):
            try:
                body = zlib.decompress(body, 16 + zlib.MAX_WBITS)
            except zlib.error as e:
                raise FetchError("bad gzip: %s" % e)
        return body


class Feed:
    """One product's fetch schedule and outcome."""

    def __init__(self, name, period_s):
        self.name = name
        self.period_s = period_s
        self.due = 0.0
        self.cycle_end = 0.0  # monotonic end of the period of the last scheduled try
        self.cycle_failed = 0  # failed tries in that period
        self.tries = 0  # failed tries since the last success
        self.why = None  # the last failure
        self.last_ok = None  # wall time of the last successful fetch
        self.failing = False
        self.fetches = 0
        self.failures = 0
        self.retries = 0  # tries made before the normal schedule, after a failure
        self.held = []  # the products of the last body, for a 304


class Plugin(plugin.PluginBase):
    # a stop waits out at most one socket timeout
    join_timeout = 12.0

    def __init__(self, name, config, config_meta):
        super(Plugin, self).__init__(name, config, config_meta)
        config = config or {}
        self.status = OrderedDict()
        self.wall_clock = time.time
        self.monotonic = time.monotonic
        self.fetcher = Fetcher(float(config.get("timeout_s", 10)), self.stopping)
        self.box = None
        box = config.get("box", DEFAULT_BOX)
        if box not in (None, ""):
            self.box = nexrad.parse_box(str(box))
            if self.box is None:
                self.log.error("box: %r is not south,west,north,east; using every station" % (box,))
        self.feeds = OrderedDict()
        if config.get("text", True):
            for name in ("metar", "taf", "pirep", "advisory"):
                self.feeds[name] = Feed(name, self._period(config, name))
        self.radar_feed = None
        if config.get("radar", True):
            self.radar_feed = Feed("radar", self._period(config, "radar"))
        text_periods = [f.period_s for f in self.feeds.values()]
        # a source counts as fetching while its last success is within two
        # periods and a minute: one missed cycle is not an outage
        self.store = weather.WeatherStore(
            self.log, source=weather.SOURCE_INTERNET,
            fresh_s=2 * max(text_periods or [0]) + 60,
        )
        self.mosaic = nexrad.Mosaic(
            self.log, source=weather.SOURCE_INTERNET,
            fresh_s=2 * (self.radar_feed.period_s if self.radar_feed else 0) + 60,
        )
        self.registered = False
        self.refused = None
        self.observed = None  # the radar image held, its valid time
        self.tick_at = 0.0

    def _period(self, config, name):
        value = config.get(name + "_s", DEFAULT_S[name])
        try:
            value = float(value)
        except (TypeError, ValueError):
            self.log.error("%s_s: %r is not a number; using %d" % (name, value, DEFAULT_S[name]))
            value = DEFAULT_S[name]
        if value < FLOOR_S[name]:
            self.log.warning("%s_s: %g is faster than the product updates; using %d"
                             % (name, value, FLOOR_S[name]))
            value = FLOOR_S[name]
        return value

    # -- the worker ---------------------------------------------------------

    def worker_setup(self):
        held = weather.register(self.store)
        if held is not None:
            self.refused = held
            self.log.error(
                "a %r weather source is already running; not fetching (one "
                "weather source per installation: turn the other off)" % held
            )
            self.status["State"] = "off: %s weather source running" % held
            return
        self.registered = True
        if self.radar_feed is not None:
            nexrad.register(self.mosaic)
        self.status["State"] = "fetching"

    def loop_body(self):
        if self.registered:
            self.poll()
        self.stopping.wait(TICK_S)

    def stop(self):
        try:
            super(Plugin, self).stop()
        finally:
            if self.registered:
                nexrad.unregister(self.mosaic)
                weather.unregister(self.store)
                self.registered = False

    def get_status(self):
        return self.status

    # -- one pass -----------------------------------------------------------

    def poll(self):
        """Fetch every feed that is due, then purge and refresh the status."""
        tick = self.monotonic()
        for feed in self.feeds.values():
            if tick >= feed.due and not self.stopping.is_set():
                self._try(feed, self.fetch_text)
        if self.radar_feed is not None and tick >= self.radar_feed.due \
                and not self.stopping.is_set():
            self._try(self.radar_feed, self.fetch_radar)
        oks = [f.last_ok for f in self.feeds.values()]
        with self.store.lock:
            self.store.last_fetch = min(oks) if oks and None not in oks else None
        if self.radar_feed is not None:
            with self.mosaic.lock:
                self.mosaic.last_fetch = self.radar_feed.last_ok
        if tick >= self.tick_at:
            self.tick_at = tick + TICK_S
            now = self.wall_clock()
            self.store.purge(now)
            self.mosaic.purge(now)
            self.update_status(now)

    def _try(self, feed, fetch):
        """One try of a due feed, and when the next one is due.

        A success starts a full period from this try, so a feed never runs
        faster than its period (and so its FLOOR_S) after a success.  A
        failure retries after RETRY_S while the retry starts inside the
        period the last scheduled try began; otherwise the next try is that
        period's end, the normal schedule."""
        start = self.monotonic()
        if start >= feed.cycle_end:
            feed.cycle_end = start + feed.period_s
            feed.cycle_failed = 0
        else:
            feed.retries += 1
        fetch(feed)  # sets feed.failing, as the try came out
        if not feed.failing:
            feed.tries = 0
            feed.due = start + feed.period_s
            feed.cycle_end = feed.due
            return
        feed.tries += 1
        feed.cycle_failed += 1
        after = self.monotonic()
        n = feed.cycle_failed
        if n <= len(RETRY_S) and after + RETRY_S[n - 1] < feed.cycle_end:
            feed.due = after + RETRY_S[n - 1]
            then = "retrying in %d s" % RETRY_S[n - 1]
        else:
            feed.due = feed.cycle_end
            then = "next try in %d s" % max(0, round(feed.due - after))
        # once per outage: the recovery line closes it
        if feed.tries == 1:
            self.log.warning("%s: fetch failed (%s); %s, keeping what is held until it ages out"
                             % (feed.name, feed.why, then))

    def _failed(self, feed, why):
        feed.failures += 1
        feed.why = why
        feed.failing = True

    def _ok(self, feed, rx):
        if feed.failing:
            # a warning, so the journal pairs every failure with its recovery
            tries = "%d failed %s" % (feed.tries, "try" if feed.tries == 1 else "tries")
            if feed.last_ok is None:
                self.log.warning("%s: fetching after %s since the start" % (feed.name, tries))
            else:
                self.log.warning("%s: fetching again after %s, %.0f s since the last success"
                                 % (feed.name, tries, rx - feed.last_ok))
        feed.failing = False
        feed.last_ok = rx

    def fetch_text(self, feed):
        url = {"metar": awc.METARS, "taf": awc.TAFS, "pirep": awc.PIREPS,
               "advisory": awc.ADVISORIES}[feed.name]
        feed.fetches += 1
        rx = self.wall_clock()
        try:
            body = self.fetcher.get(url)
        except FetchError as e:
            self._failed(feed, e)
            return
        if body is None:
            # not changed since the last body: still being sent, so its
            # products are received again now
            products = [p._replace(last_rx=rx) for p in feed.held]
        else:
            try:
                if feed.name == "metar":
                    products, undated = awc.parse_metars(body, rx, self.box)
                elif feed.name == "taf":
                    products, undated = awc.parse_tafs(body, rx, self.box)
                elif feed.name == "pirep":
                    products, undated = awc.parse_pireps(body, rx, self.box)
                else:
                    products, undated = awc.parse_advisories(body, rx)
            except Exception as e:  # malformed XML: the feed failed
                self.fetcher.validators.pop(url, None)
                self._failed(feed, "unreadable: %s" % e)
                return
            self.store.counts["undated"] += undated
        feed.held = products
        self.store.put(products)
        self._ok(feed, rx)

    def fetch_radar(self, feed):
        feed.fetches += 1
        rx = self.wall_clock()
        try:
            body = self.fetcher.get(radar.CURRENT_JSON, conditional=False)
        except FetchError as e:
            self._failed(feed, e)
            return
        valid = radar.parse_valid(body)
        if valid is None:
            self._failed(feed, "no valid time in %s" % radar.CURRENT_JSON)
            return
        if nexrad.is_old(valid, rx, self.mosaic.old_s):
            # the source has stopped updating: not a successful fetch, and
            # the held picture ages out
            self._failed(feed, "image valid %s is old" % weather._iso(valid))
            return
        if valid == self.observed:
            self._ok(feed, rx)
            return
        url = time.strftime(radar.ARCHIVE_PNG, time.gmtime(valid))
        try:
            png = self.fetcher.get(url, conditional=False)
            pixels = radar.decode_png(png)
        except (FetchError, ValueError) as e:
            self._failed(feed, e)
            return
        if pixels.shape != (radar.HEIGHT, radar.WIDTH):
            self._failed(feed, "image is %d x %d, not %d x %d" % (
                pixels.shape[1], pixels.shape[0], radar.WIDTH, radar.HEIGHT))
            return
        blocks = radar.cut(pixels)
        if not self.mosaic.replace(blocks, valid, rx):
            self._failed(feed, "image valid %s is older than the one held"
                         % weather._iso(valid))
            return
        self.observed = valid
        self._ok(feed, rx)

    def update_status(self, now):
        kinds = self.store.kind_counts()
        self.status["Products"] = ", ".join("%s %d" % kv for kv in sorted(kinds.items()))
        self.status["Undated"] = self.store.counts["undated"]
        for feed in list(self.feeds.values()) + [self.radar_feed]:
            if feed is None:
                continue
            self.status[feed.name] = "%s, last ok %s, %d fetches, %d failed, %d retries" % (
                "failing" if feed.failing else "ok", weather._iso(feed.last_ok),
                feed.fetches, feed.failures, feed.retries)
        if self.radar_feed is not None:
            blocks = self.mosaic.product_counts()
            self.status["Radar image"] = weather._iso(self.observed)
            self.status["NEXRAD blocks"] = ", ".join(
                "%s %d" % (name, blocks.get(name, 0))
                for name in (nexrad.PRODUCT_NAMES[p] for p in nexrad.PRODUCTS))
