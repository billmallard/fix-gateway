#  SPDX-License-Identifier: GPL-2.0-or-later
#
# What every plugin that listens on the aircraft's network shares (WEB1,
# AER-7732): the client allow-list, and an HTTP server that caps its
# connections and drops a client the allow-list refuses before reading a
# byte.  fpl_exchange's page, the aircraft page and gdl90_out's discovery
# filter use this one copy.
#
# The pages register here while they serve, so each can link to the others
# without knowing their config.  The module is outside fixgw.plugins on
# purpose: the database attributes a write to the innermost plugin module on
# the stack (database.py), and nothing here writes.
"""fixgw.lanserver: the allow-list and capped HTTP server the network plugins share."""

import ipaddress
import sys
import threading
from http.server import ThreadingHTTPServer

#: Connections served at once; the next is closed unanswered.
MAX_CONNECTIONS = 4


def parse_allow(value, log, option="allow", refusal="refusing every client"):
    """The networks a client may connect from, or None for any.

    An entry that does not parse must not open the filter: the result then
    matches nobody, and the error is logged as "<option>: <entry> is not an
    IPv4 network; <refusal>" (the stratux plugin's ``source`` rule)."""
    if value is None or value == "" or value == []:
        return None
    entries = value if isinstance(value, list) else [value]
    nets = []
    for entry in entries:
        try:
            nets.append(ipaddress.IPv4Network(str(entry).strip(), strict=False))
        except ValueError:
            log.error("%s: %r is not an IPv4 network; %s" % (option, entry, refusal))
            return []
    return nets


def allowed(nets, address):
    if nets is None:
        return True
    try:
        addr = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return any(addr in n for n in nets)


class Server(ThreadingHTTPServer):
    """A ThreadingHTTPServer that refuses clients outside *allow* and serves
    at most *max_connections* at once, counting each one it drops."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, allow, log, name="lanserver", max_connections=MAX_CONNECTIONS):
        self.allow = allow
        self.log = log
        self.name = name
        self.slots = threading.BoundedSemaphore(max_connections)
        self.dropped = 0
        super().__init__(address, handler)

    def verify_request(self, request, client_address):
        if not allowed(self.allow, client_address[0]):
            self.dropped += 1
            return False
        if not self.slots.acquire(blocking=False):
            self.dropped += 1
            return False
        return True

    def handle_error(self, request, client_address):
        # socketserver prints a traceback to stderr; a client that hangs up
        # mid-reply is routine on Wi-Fi.
        e = sys.exc_info()[1]
        if isinstance(e, (BrokenPipeError, ConnectionResetError, TimeoutError)):
            self.log.debug("%s: %s: %s" % (self.name, client_address[0], e))
        else:
            self.log.warning("%s: request from %s failed: %r" % (self.name, client_address[0], e))

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


# --- the pages, so each can link to the others ------------------------------

_pages = {}
_pages_lock = threading.Lock()


def register(name, title, server):
    """Offer *server*'s page to the other pages as a link named *title*."""
    with _pages_lock:
        _pages[name] = (title, server.server_address[1])


def unregister(name):
    with _pages_lock:
        _pages.pop(name, None)


def links(own, local_address):
    """[(title, url)] for every registered page but *own*, in name order.

    The host is the address the client reached this page on, so the link
    works from whatever network the phone is on; no Host header is trusted."""
    with _pages_lock:
        pages = sorted((n, t, p) for n, (t, p) in _pages.items() if n != own)
    return [(t, "http://%s:%d/" % (local_address, p)) for _, t, p in pages]
