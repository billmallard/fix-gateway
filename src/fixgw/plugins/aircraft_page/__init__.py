#  SPDX-License-Identifier: GPL-2.0-or-later
#
# The aircraft's own web page, read-only (WEB1, AER-7732, fix-gateway#442).
#
# A small HTTP server on the aircraft's network: the gateway's status (its
# version, every plugin running or not with its own status, the plugins that
# failed to load), every FIX key with its value, units, quality flags and
# writer, and the data packs' currency from makerplane-data's status file.
# Each page is also JSON, the page's read API (doc/plugins/aircraft_page.md).
#
# Read-only, with no exceptions.  It reads status.get_dict() and
# database.writers() per request and never writes a key or adds a callback:
# a callback runs in the writing plugin's thread, so a slow page would stall
# that plugin.  Writes are attributed to the innermost plugin module on the
# stack, so this plugin's name never appearing in writers() is the test that
# it wrote nothing.  The flight-plan exchange stays in fpl_exchange; the two
# pages link to each other through fixgw.lanserver.
#
# The home page is the node diagram (WEB1b, AER-7816, fix-gateway#445): the
# plugins, the CAN-FIX nodes, the engines and the tanks, built by graph.py
# from the same reads and drawn by diagram.py.  The status page moved to
# /status.
#
# WEB2 (AER-7815, fix-gateway#443) adds the data recorder's files, each a
# download, and the gateway's recent log from fixgw.logring.  A download is
# found by name in the listing made for that request, never by joining the
# request path onto the recorder's directory, so no path can name a file
# outside it; the listing leaves out anything that is not a regular file
# inside that directory, a symlink included.
#
# BRF55 (AER-7863, fix-gateway#472) adds each flight, one gateway run, as a
# Garmin G3X Touch CSV, converted as it downloads by
# fixgw.plugins.data_recorder.g3x.  It is found the same way, by name in a
# fresh listing.
"""fixgw.plugins.aircraft_page: the node diagram, the gateway's status, keys, pack currency, recordings and
recent log, read-only, over HTTP."""

import datetime
import html
import json
import logging
import math
import os
import stat
import urllib.parse
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler

import fixgw
import fixgw.database as database
import fixgw.plugin as plugin
import fixgw.status as status
import fixgw.plugins.data_recorder as data_recorder
from fixgw import lanserver, logring
from fixgw.plugins.aircraft_page import diagram
from fixgw.plugins.aircraft_page import graph as nodegraph
from fixgw.plugins.data_recorder import g3x, segments

NAME = "aircraft_page"
TITLE = "Aircraft status"
PORT = 8000
#: Seconds a connection may sit idle on one read before it is dropped.
REQUEST_TIMEOUT_S = 10.0
#: Connections served at once; the next is closed unanswered.
MAX_CONNECTIONS = 4
#: The read API's version, in every JSON reply.  It changes only when a
#: field is removed or changes meaning; new fields keep it.
API_VERSION = 1
#: Where makerplane-data's `pyefis-data status --json --out` writes.
PACK_STATUS = "~/.makerplane/pyefis/status.json"
#: The largest status file read; a real one is a few kilobytes.
PACK_STATUS_MAX = 1048576
#: Where makerplane-data's config-pull writes the aircraft profile (WEB5,
#: makerplane-data docs/panel_config_format.md): beside pyEfis's config.
PROFILE = "~/makerplane/pyefis/config/aircraft_profile.json"
#: The largest profile read.
PROFILE_MAX = 1048576
#: Seconds between reloads of the diagram page.
REFRESH_S = 5
#: The longest name filter honoured.
FILTER_MAX = 64
PACK_FIELDS = ("id", "name", "kind", "status", "severity", "cycle", "effective", "expires", "days",
               "next_cycle", "next_effective", "detail")
ADVISORY_FIELDS = ("id", "severity", "title", "applies", "action")
FLAGS = ("old", "bad", "fail", "secfail")
#: Bytes read and sent at a time when serving a recording.
CHUNK = 65536
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def _plain(v):
    """*v* as JSON can carry it: a non-finite float as its text, anything
    else JSON has no type for as its str()."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, dict):
        return OrderedDict((str(k), _plain(x)) for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


def _running_recorder():
    """The data recorder this gateway loaded, as {"root", "running",
    "open"}, or None when it loaded none."""
    st = status.get_object()
    for p in (list(st.plugins.values()) if st is not None else []):
        if isinstance(p, data_recorder.Plugin):
            store = p.thread.store
            return {"root": segments.root(p.config), "running": p.is_running(),
                    "open": store.open.path if store is not None and store.open is not None else None}
    return None


def _regular_inside(path, real_root):
    """Whether *path* is a regular file, not a symlink, inside *real_root*."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
    except OSError:
        return False
    real = os.path.realpath(path)
    return os.path.commonpath([real, real_root]) == real_root


def _level(text):
    """A level name or number as a number; anything else is every level."""
    text = text.strip().upper()
    if text.isdigit():
        return int(text)
    return logging.getLevelName(text) if text in LEVELS else logging.NOTSET


def _field(doc, name):
    """A scalar field of an untrusted document, or None."""
    v = doc.get(name) if isinstance(doc, dict) else None
    return v if v is None or isinstance(v, (bool, int, float, str)) else None


class Reader:
    """Everything the page shows, read fresh on each call.

    The sources are passed in so a test can stand them up; the plugin
    passes the gateway's own."""

    def __init__(self, pack_path, get_status=status.get_dict, get_failures=None,
                 writers=database.writers, listkeys=database.listkeys, item=database.get_raw_item,
                 get_modules=None, variables=lambda: database.variables, profile_path=None,
                 recorder=_running_recorder, ring=logring.get, ident=""):
        self.pack_path = pack_path
        self.profile_path = profile_path
        self.ident = ident
        self.recorder = recorder
        self.ring = ring
        self.get_status = get_status
        self.get_failures = get_failures or (lambda: getattr(status.get_object(), "load_failures", {}) or {})
        self.get_modules = get_modules or _modules
        self.variables = variables
        self.get_writers = writers
        self.listkeys = listkeys
        self.item = item

    def status(self):
        raw = self.get_status()
        failures = self.get_failures()
        modules = self.get_modules()
        gateway = OrderedDict()
        plugins = []
        failed = []
        for k, v in raw.items():
            if not k.startswith("Connection: "):
                gateway[k] = _plain(v)
                continue
            name = k[len("Connection: "):]
            d = OrderedDict(v) if isinstance(v, dict) else OrderedDict()
            running = bool(d.pop("Running", False))
            if name in failures:
                failed.append(OrderedDict([("name", name), ("error", str(failures[name]))]))
            else:
                plugins.append(OrderedDict([("name", name), ("running", running), ("writes_as", modules.get(name)),
                                            ("status", _plain(d))]))
        gateway.pop("Version", None)
        return OrderedDict([("api", API_VERSION), ("version", fixgw.__version__), ("gateway", gateway),
                            ("plugins", plugins), ("load_failures", failed)])

    def keys(self, name="", every=False, node=None):
        """Rows for the keys whose name or description holds *name*
        (any case): those a plugin has written, or every key.  With *node*,
        a node of the diagram, only that node's keys, written or not."""
        writers = self.get_writers()
        needle = name.upper()
        rows = []
        only = None
        label = None
        if node:
            found = [n for n in self.graph(writers)["nodes"] if n["id"] == node]
            only = set(found[0]["keys"]) if found else set()
            label = found[0]["label"] if found else None
            every = True
        for key in sorted(self.listkeys()):
            if not every and key not in writers:
                continue
            if only is not None and key not in only:
                continue
            item = self.item(key)
            if needle and needle not in key.upper() and needle not in str(item.description).upper():
                continue
            value, annunciate, old, bad, fail, secfail = item.value
            rows.append(OrderedDict([
                ("key", key), ("description", item.description), ("value", _plain(value)),
                ("units", item.units), ("old", bool(old)), ("bad", bool(bad)), ("fail", bool(fail)),
                ("secfail", bool(secfail)), ("annunciate", bool(annunciate)),
                ("writers", list(writers.get(key, []))),
            ]))
        out = OrderedDict([("api", API_VERSION), ("filter", name), ("every", every), ("count", len(rows)),
                           ("total", len(self.listkeys())), ("keys", rows)])
        if node:
            out["node"] = OrderedDict([("id", node), ("label", label)])
        return out

    def profile(self):
        """The delivered aircraft profile, or None and the reason."""
        if not self.profile_path:
            return None, "no aircraft profile path is configured"
        try:
            if os.stat(self.profile_path).st_size > PROFILE_MAX:
                return None, "the aircraft profile is larger than %d bytes" % PROFILE_MAX
            with open(self.profile_path, "rb") as f:
                return json.loads(f.read(PROFILE_MAX).decode("utf-8")), None
        except FileNotFoundError:
            return None, "no aircraft profile on this box"
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as e:
            return None, "the aircraft profile cannot be read (%s)" % type(e).__name__

    def graph(self, writers=None):
        """The node diagram's document (graph.py), from this reader's
        sources, read now."""
        writers = self.get_writers() if writers is None else writers
        v = self.variables()
        counts = {"engines": v.get("e", 0), "cylinders": v.get("c", 0), "tanks": v.get("t", 0)}
        have = set(self.listkeys())
        values = {}
        for key in nodegraph.instrument_keys(counts):
            if key not in have:
                continue
            item = self.item(key)
            value, _, old, bad, fail, secfail = item.value
            values[key] = {"value": _plain(value), "units": item.units, "old": bool(old), "bad": bool(bad),
                           "fail": bool(fail), "secfail": bool(secfail)}
        profile, reason = self.profile()
        doc = nodegraph.build(self.status(), writers, counts, values, profile, reason)
        doc["profile"] = OrderedDict([("file", self.profile_path), ("read", profile is not None),
                                      ("reason", reason)])
        return doc

    def packs(self):
        """The pack currency from the status file, or state "unknown" with
        the reason.  Fields the page does not know are ignored."""
        out = OrderedDict([("api", API_VERSION), ("state", "unknown"), ("reason", None), ("file", self.pack_path),
                           ("written", None), ("generated", None), ("worst", None), ("packs", []),
                           ("advisories", None)])
        try:
            st = os.stat(self.pack_path)
            if st.st_size > PACK_STATUS_MAX:
                out["reason"] = "the status file is larger than %d bytes" % PACK_STATUS_MAX
                return out
            with open(self.pack_path, "rb") as f:
                doc = json.loads(f.read(PACK_STATUS_MAX).decode("utf-8"))
        except FileNotFoundError:
            out["reason"] = "no status file on this box"
            return out
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as e:
            out["reason"] = "the status file cannot be read (%s)" % type(e).__name__
            return out
        if not isinstance(doc, dict) or not isinstance(doc.get("packs"), list):
            out["reason"] = "the status file has no pack list"
            return out
        if doc.get("ok") is False:
            out["reason"] = "the last status check failed: %s" % (_field(doc, "error") or "no reason given")
            return out
        out["state"] = "known"
        out["written"] = datetime.datetime.fromtimestamp(st.st_mtime, datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        out["generated"] = _field(doc, "generated")
        out["worst"] = _field(doc, "worst")
        out["packs"] = [OrderedDict((k, _field(p, k)) for k in PACK_FIELDS) for p in doc["packs"]
                        if isinstance(p, dict)]
        adv = doc.get("advisories")
        if isinstance(adv, dict):
            active = adv.get("active") if isinstance(adv.get("active"), list) else []
            out["advisories"] = OrderedDict([
                ("enabled", bool(adv.get("enabled"))), ("checked", _field(adv, "checked")),
                ("error", _field(adv, "error")),
                ("active", [OrderedDict((k, _field(a, k)) for k in ADVISORY_FIELDS) for a in active
                            if isinstance(a, dict)]),
            ])
        return out

    def _files(self, root):
        """(rows, {name: path}, {name: run}) for every recording under
        *root*, newest first, and each flight's G3X CSV by its name.  Only
        what this lists can be downloaded."""
        real_root = os.path.realpath(root)
        rows, paths, flights = [], OrderedDict(), OrderedDict()
        # A flight is a gateway run; its CSV hangs off the run's first
        # segment and covers every segment of the run that is listed.
        starts = {}
        for run in segments.runs(root):
            run = [s for s in run if _regular_inside(s.path, real_root)]
            if run:
                starts[run[0].path] = run
        for seg in reversed(segments.list_segments(root)):
            if not _regular_inside(seg.path, real_root):
                continue
            try:
                size = os.path.getsize(seg.path)
            except OSError:
                # Pruned by the recorder since the walk.
                continue
            name = os.path.basename(seg.path)
            row = OrderedDict([("name", name), ("date", seg.opened.strftime("%Y-%m-%d")),
                               ("opened", seg.opened.strftime("%H:%M:%S")), ("index", seg.index),
                               ("bytes", size), ("frames", None), ("g3x", None)])
            paths[name] = seg.path
            run = starts.get(seg.path)
            if run is not None:
                csv_name = name[:-len(".json")] + ".csv"
                row["g3x"] = OrderedDict([("name", csv_name), ("segments", len(run))])
                flights[csv_name] = run
            if _regular_inside(seg.frames_path, real_root):
                fname = os.path.basename(seg.frames_path)
                try:
                    row["frames"] = OrderedDict([("name", fname), ("bytes", os.path.getsize(seg.frames_path))])
                    paths[fname] = seg.frames_path
                except OSError:
                    pass
            rows.append(row)
        return rows, paths, flights

    def recordings(self):
        """The data recorder's files, newest first, or state "off" or
        "empty" with the reason."""
        out = OrderedDict([("api", API_VERSION), ("state", "off"), ("reason", None), ("directory", None),
                           ("recording", None), ("count", 0), ("bytes", 0), ("files", [])])
        rec = self.recorder()
        if rec is None:
            out["reason"] = "the data recorder is off on this gateway"
            return out
        out["directory"] = rec["root"]
        try:
            rows = self._files(rec["root"])[0]
        except OSError as e:
            rows = []
            out["reason"] = "the recordings directory cannot be read (%s)" % type(e).__name__
        open_name = os.path.basename(rec["open"]) if rec["open"] and rec["running"] else None
        for r in rows:
            r["recording"] = r["name"] == open_name
        out["recording"] = open_name if any(r["recording"] for r in rows) else None
        out["files"] = rows
        out["count"] = len(rows)
        out["bytes"] = sum(r["bytes"] + (r["frames"]["bytes"] if r["frames"] else 0) for r in rows)
        if rows:
            out["state"] = "on" if rec["running"] else "stopped"
        else:
            out["state"] = "empty"
            out["reason"] = out["reason"] or "no recordings yet"
        return out

    def recording_path(self, name):
        """The file a listed recording *name* is, or None.  *name* is looked
        up in a fresh listing and never joined onto a path."""
        rec = self.recorder()
        if rec is None:
            return None
        try:
            return self._files(rec["root"])[1].get(name)
        except OSError:
            return None

    def flight(self, name):
        """The run a listed flight CSV *name* covers, oldest segment first,
        or None.  Looked up in a fresh listing, as :meth:`recording_path`."""
        rec = self.recorder()
        if rec is None:
            return None
        try:
            return self._files(rec["root"])[2].get(name)
        except OSError:
            return None

    def log_records(self, level="", logger=""):
        """The ring's records at *level* or above from *logger* (and the
        loggers below it), oldest first, as logring.Record."""
        ring = self.ring()
        return [] if ring is None else ring.records(_level(level), logger)

    def log(self, level="", logger=""):
        """The recent log, filtered as :meth:`log_records`."""
        ring = self.ring()
        out = OrderedDict([("api", API_VERSION), ("state", "off"), ("capacity", 0), ("held", 0),
                           ("level", level), ("logger", logger), ("count", 0), ("records", [])])
        if ring is None:
            return out
        held = ring.records()
        rows = self.log_records(level, logger)
        out.update([("state", "on"), ("capacity", ring.capacity), ("held", len(held)), ("count", len(rows))])
        out["records"] = [OrderedDict([
            ("time", datetime.datetime.fromtimestamp(r.created).isoformat(timespec="milliseconds")),
            ("level", r.levelname), ("logger", r.logger), ("message", r.message)]) for r in rows]
        return out


def _modules():
    return _modules_of(getattr(status.get_object(), "plugins", {}) or {})


def _modules_of(plugins):
    """{plugin name: the module its writes are attributed to}, for each
    loaded plugin.  A connection's name need not be its module's
    (flight_gear_simulator is fgfs)."""
    out = {}
    for name, p in plugins.items():
        module = type(p).__module__
        if module.startswith("fixgw.plugins."):
            out[name] = module[len("fixgw.plugins."):].split(".")[0]
    return out


# --- HTML ----------------------------------------------------------------------

STYLE = """body{font-family:-apple-system,sans-serif;margin:1em;font-size:1.05em}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.25em .4em;
border-bottom:1px solid #ccc;vertical-align:top;overflow-wrap:break-word}
.w{white-space:nowrap}.p{overflow-wrap:anywhere}th{background:#eee}
.k{font-family:monospace}.f{font-weight:700;color:#a00}small{color:#555}
input[type=search]{font-size:1em;width:60%}nav a{margin-right:1em}
.m{font-family:monospace;white-space:pre-wrap;overflow-wrap:anywhere}
.r{border-bottom:1px solid #ccc;padding:.3em 0}
svg{max-width:44em;display:block}svg a:hover rect{stroke-width:2.5}"""


def _doc(title, body, links, refresh=None):
    # Spaces between the links, so the bar wraps at a phone's width.
    nav = ('<a href="/">Diagram</a> <a href="/status">Status</a> <a href="/keys">Keys</a> '
           '<a href="/recordings">Recordings</a> <a href="/log">Log</a> <a href="/api">JSON</a>') + "".join(
        ' <a href="%s">%s</a>' % (html.escape(url), html.escape(t)) for t, url in links)
    meta = '<meta http-equiv="refresh" content="%d">\n' % refresh if refresh else ""
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n%s"
            "<title>%s</title><style>%s</style></head><body>\n<nav>%s</nav>\n<h2>%s</h2>\n%s\n"
            "<p><small>Read-only. Nothing on this page changes the aircraft.</small></p>\n</body></html>\n"
            % (meta, html.escape(title), STYLE, nav, html.escape(title), body)).encode("utf-8")


def _e(v):
    return html.escape(str(v))


#: The longest description shown in the key table; the whole one is the
#: cell's tooltip and is in the JSON.
DESCRIPTION_SHOWN = 60


def _shown(v):
    """A value as the key table shows it: a float to six decimals at most
    (a latitude keeps its places, a computed altitude loses its noise)."""
    if isinstance(v, float) and math.isfinite(v):
        return ("%.6f" % v).rstrip("0").rstrip(".") if v != int(v) else "%.1f" % v
    return v


def _short(text):
    text = str(text)
    return text if len(text) <= DESCRIPTION_SHOWN else text[:DESCRIPTION_SHOWN - 3].rstrip() + "..."


def _status_html(s, p):
    out = ["<p>fix-gateway %s</p>" % _e(s["version"])]
    out.append("<h3>Plugins</h3><table><tr><th>Plugin</th><th>Running</th><th>Status</th></tr>")
    for pl in s["plugins"]:
        detail = "<br>".join("%s: %s" % (_e(k), _e(v)) for k, v in pl["status"].items())
        out.append("<tr><td>%s</td><td>%s</td><td><small>%s</small></td></tr>" % (
            _e(pl["name"]), "yes" if pl["running"] else '<span class="f">NO</span>', detail))
    out.append("</table>")
    out.append("<h3>Failed to load</h3>")
    if s["load_failures"]:
        out.append("<table>" + "".join('<tr><td>%s</td><td class="f">%s</td></tr>' % (_e(f["name"]), _e(f["error"]))
                                       for f in s["load_failures"]) + "</table>")
    else:
        out.append("<p>None.</p>")
    out.append(_packs_html(p))
    out.append("<h3>Gateway</h3><table>")
    for k, v in s["gateway"].items():
        if isinstance(v, dict):
            v = ", ".join("%s: %s" % (a, b) for a, b in v.items())
        out.append('<tr><td>%s</td><td class="p">%s</td></tr>' % (_e(k), _e(v)))
    out.append("</table>")
    return "\n".join(out)


def _packs_html(p):
    out = ["<h3>Data packs</h3>"]
    if p["state"] != "known":
        out.append("<p>Pack currency: unknown (%s).</p>" % _e(p["reason"]))
        return "\n".join(out)
    out.append("<p><small>From the status file written %s.</small></p>" % _e(p["written"]))
    out.append("<table><tr><th>Pack</th><th>Cycle</th><th>Status</th><th>Expires</th></tr>")
    for k in p["packs"]:
        out.append("<tr><td>%s</td><td>%s</td><td>%s<br><small>%s</small></td><td>%s</td></tr>" % (
            _e(k["name"] or k["id"] or "?"), _e(k["cycle"] or "-"), _e(k["status"] or "?"),
            _e(k["detail"] or ""), _e(k["expires"] or "-")))
    out.append("</table>")
    adv = p["advisories"]
    if adv is None or not adv["enabled"]:
        out.append("<p>Advisories: not checked on this box.</p>")
    elif adv["active"]:
        out.append("<p>Advisories:</p><ul>" + "".join(
            "<li>%s [%s] %s (%s). %s</li>" % (_e(a["id"]), _e(a["severity"]), _e(a["title"]), _e(a["applies"]),
                                               _e(a["action"] or "")) for a in adv["active"]) + "</ul>")
    else:
        out.append("<p>Advisories: none apply.</p>")
    return "\n".join(out)


def _diagram_html(g):
    return "\n".join([
        "<p><small>Green: running. Red: stopped, or failed to load (dashed). A red value carries a quality "
        "flag. Tap a box for its keys. Redrawn every %d s.</small></p>" % REFRESH_S,
        diagram.render(g),
        '<p><small>The same graph as JSON: <a href="/api/graph">/api/graph</a>.</small></p>',
    ])


def _keys_html(k):
    every = k["every"]
    if k.get("node"):
        n = k["node"]
        return "\n".join([
            "<p>%d keys of %s. <a href=\"/\">Back to the diagram</a></p>" % (
                k["count"], _e(n["label"] or "a node no longer on the diagram (%s)" % n["id"])),
            _key_table(k)])
    out = ['<form method="get" action="/keys"><input type="search" name="q" value="%s" placeholder="Key or description">'
           '%s <button type="submit">Filter</button></form>' % (
               _e(k["filter"]), '<input type="hidden" name="all" value="1">' if every else "")]
    q = urllib.parse.quote(k["filter"])
    if every:
        out.append('<p>%d of all %d keys. <a href="/keys?q=%s">Only keys a plugin has written</a></p>' % (
            k["count"], k["total"], q))
    else:
        out.append('<p>%d keys a plugin has written. <a href="/keys?all=1&amp;q=%s">Every key (%d)</a></p>' % (
            k["count"], q, k["total"]))
    out.append(_key_table(k))
    return "\n".join(out)


def _key_table(k):
    out = []
    out.append("<table><tr><th>Key</th><th>Value</th><th>Flags</th><th>Writer</th></tr>")
    for r in k["keys"]:
        flags = " ".join(f.upper() for f in FLAGS if r[f])
        out.append('<tr><td class="k" title="%s">%s<br><small>%s</small></td><td>%s %s</td>'
                   '<td class="f">%s</td><td class="w">%s</td></tr>' % (
                       _e(r["description"]), _e(r["key"]), _e(_short(r["description"])), _e(_shown(r["value"])),
                       _e(r["units"]), flags, _e(", ".join(r["writers"]) or "-")))
    out.append("</table>")
    return "\n".join(out)


def _size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return ("%d %s" if unit == "bytes" else "%.1f %s") % (n, unit)
        n /= 1000.0


def _recordings_html(r):
    out = []
    if r["state"] == "off":
        return "<p>No recordings: %s.</p>" % _e(r["reason"])
    out.append("<p><small>In %s.</small></p>" % _e(r["directory"]))
    if r["state"] == "empty":
        out.append("<p>No recordings: %s.</p>" % _e(r["reason"]))
        return "\n".join(out)
    out.append("<p>%d recordings, %s.%s</p>" % (
        r["count"], _size(r["bytes"]), "" if r["state"] == "on" else " The recorder is not running."))
    out.append("<table><tr><th>Opened</th><th>Recording</th><th>Size</th></tr>")
    for f in r["files"]:
        q = urllib.parse.quote(f["name"])
        frames = ""
        if f["frames"]:
            frames = '<br><small><a href="/recordings/%s">CAN frames</a> %s</small>' % (
                urllib.parse.quote(f["frames"]["name"]), _size(f["frames"]["bytes"]))
        note = " <small>(being written)</small>" if f["recording"] else ""
        if f["g3x"]:
            n = f["g3x"]["segments"]
            frames += '<br><small><a href="/flights/%s">Flight as G3X CSV</a> (%s)</small>' % (
                _e(urllib.parse.quote(f["g3x"]["name"])),
                "this recording" if n == 1 else "this and the next %d recordings" % (n - 1))
        out.append('<tr><td class="w">%s<br>%s</td><td class="p"><a href="/recordings/%s">%s</a>%s%s</td>'
                   '<td class="w">%s</td></tr>'
                   % (_e(f["date"]), _e(f["opened"]), _e(q), _e(f["name"]), note, frames, _size(f["bytes"])))
    out.append("</table>")
    out.append("<p><small>A recording being written downloads what is on disk now. A flight is one "
               "gateway run, from start to shutdown; its G3X CSV is in the Garmin G3X Touch data log format, "
               "for FlySto, Savvy and other tools that read G3X logs: one row a second, blank where the "
               "gateway had no value.</small></p>")
    return "\n".join(out)


def _log_html(lg):
    if lg["state"] != "on":
        return "<p>The recent log is off (recent log records: 0 in the gateway's config).</p>"
    q = urllib.parse.urlencode([("level", lg["level"]), ("logger", lg["logger"])])
    options = "".join('<option value="%s"%s>%s</option>' % (
        lv, " selected" if lv == lg["level"].upper() else "", lv or "any") for lv in ("",) + LEVELS)
    out = ['<form method="get" action="/log">Level at least <select name="level">%s</select> '
           '<input type="search" name="logger" value="%s" placeholder="Logger, e.g. fixgw.netfix"> '
           '<button type="submit">Filter</button></form>' % (options, _e(lg["logger"])),
           '<p>%d of the %d records held (the last %d are kept), newest first. '
           '<a href="/log.txt?%s">Download as text</a></p>' % (lg["count"], lg["held"], lg["capacity"], _e(q))]
    # A record a block, not a table row: a message is often wider than a
    # phone.
    for r in reversed(lg["records"]):
        out.append('<div class="r"><small>%s <span%s>%s</span> <span class="k">%s</span></small>'
                   '<div class="m">%s</div></div>' % (
                       _e(r["time"].replace("T", " ")), ' class="f"' if r["level"] in ("ERROR", "CRITICAL") else "",
                       _e(r["level"]), _e(r["logger"]), _e(r["message"])))
    return "\n".join(out)


API_INDEX = OrderedDict([
    ("api", API_VERSION),
    ("routes", OrderedDict([
        ("/api/status", "version, every plugin with its running state and status, load failures"),
        ("/api/keys", "keys a plugin has written, or every key with all=1; q= filters by name"),
        ("/api/packs", "data pack currency from makerplane-data's status file, or state unknown"),
        ("/api/graph", "the node diagram: plugins, CAN-FIX nodes, engines and tanks as nodes and edges"),
        ("/api/recordings", "the data recorder's files, newest first; each downloads from /recordings/<name>, "
                            "and a flight's first file names its G3X CSV, from /flights/<name>"),
        ("/api/log", "the gateway's recent log records, oldest first; level= and logger= filter"),
    ])),
])


class _Chunked:
    """A text stream over a binary one, written CHUNK bytes at a time."""

    def __init__(self, raw):
        self.raw = raw
        self.parts = []
        self.size = 0

    def write(self, text):
        b = text.encode("utf-8")
        self.parts.append(b)
        self.size += len(b)
        if self.size >= CHUNK:
            self.flush()

    def flush(self):
        if self.parts:
            self.raw.write(b"".join(self.parts))
            self.parts, self.size = [], 0


def make_handler(reader, log):
    class Handler(BaseHTTPRequestHandler):
        server_version = "fixgw-aircraft-page"
        sys_version = ""
        protocol_version = "HTTP/1.0"
        timeout = REQUEST_TIMEOUT_S

        def log_message(self, format, *args):
            log.debug("%s: %s %s" % (NAME, self.client_address[0], format % args))

        def _reply(self, code, body, ctype="text/plain; charset=utf-8", extra=()):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _file(self, path, name):
            # O_NOFOLLOW: a file swapped for a symlink since the listing is
            # refused.  The size is fixed at open, so a recording still being
            # written sends what was on disk then.
            try:
                fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            except OSError:
                return self._reply(404, "Not found.\n")
            with os.fdopen(fd, "rb") as f:
                st = os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode):
                    return self._reply(404, "Not found.\n")
                left = st.st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(left))
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command == "HEAD":
                    return
                while left > 0:
                    chunk = f.read(min(CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _flight(self, run):
            # Made as it is sent: a long flight's CSV is megabytes.  No
            # Content-Length, so HTTP/1.0 ends it by closing.
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % g3x.file_name(run, reader.ident))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command == "HEAD":
                return
            out = _Chunked(self.wfile)
            try:
                g3x.export(run, out, reader.ident)
            except OSError as e:
                # Pruned by the recorder mid-export, or the client left
                log.info("%s: flight CSV ended early (%s)" % (NAME, type(e).__name__))
                return
            out.flush()

        def _log_query(self, query):
            try:
                q = urllib.parse.parse_qs(query, max_num_fields=8)
            except ValueError:
                q = {}
            return ((q.get("level") or [""])[0].strip()[:FILTER_MAX],
                    (q.get("logger") or [""])[0].strip()[:FILTER_MAX])

        def _json(self, doc):
            return self._reply(200, json.dumps(doc, indent=1) + "\n", "application/json")

        def _query(self, query):
            try:
                q = urllib.parse.parse_qs(query, max_num_fields=8)
            except ValueError:
                q = {}
            name = (q.get("q") or [""])[0].strip()[:FILTER_MAX]
            every = (q.get("all") or ["0"])[0] not in ("", "0")
            node = (q.get("node") or [""])[0].strip()[:FILTER_MAX]
            return name, every, node

        def do_GET(self):
            path, _, query = self.path.partition("?")
            links = lanserver.links(NAME, self.connection.getsockname()[0])
            if path == "/":
                return self._reply(200, _doc("Aircraft", _diagram_html(reader.graph()), links, REFRESH_S),
                                   "text/html; charset=utf-8")
            if path == "/status":
                return self._reply(200, _doc(TITLE, _status_html(reader.status(), reader.packs()), links),
                                   "text/html; charset=utf-8")
            if path == "/keys":
                return self._reply(200, _doc("Keys", _keys_html(reader.keys(*self._query(query))), links),
                                   "text/html; charset=utf-8")
            if path == "/api":
                return self._json(API_INDEX)
            if path == "/api/status":
                return self._json(reader.status())
            if path == "/api/keys":
                return self._json(reader.keys(*self._query(query)))
            if path == "/api/packs":
                return self._json(reader.packs())
            if path == "/api/graph":
                return self._json(reader.graph())
            if path == "/recordings":
                return self._reply(200, _doc("Recordings", _recordings_html(reader.recordings()), links),
                                   "text/html; charset=utf-8")
            if path.startswith("/recordings/"):
                name = urllib.parse.unquote(path[len("/recordings/"):])
                found = reader.recording_path(name)
                if found is None:
                    return self._reply(404, "Not found.\n")
                return self._file(found, os.path.basename(found))
            if path.startswith("/flights/"):
                name = urllib.parse.unquote(path[len("/flights/"):])
                run = reader.flight(name)
                if run is None:
                    return self._reply(404, "Not found.\n")
                return self._flight(run)
            if path == "/api/recordings":
                return self._json(reader.recordings())
            if path == "/log":
                return self._reply(200, _doc("Recent log", _log_html(reader.log(*self._log_query(query))), links),
                                   "text/html; charset=utf-8")
            if path == "/log.txt":
                rows = reader.log_records(*self._log_query(query))
                return self._reply(200, "".join(logring.format_record(r) + "\n" for r in rows),
                                   extra=[("Content-Disposition", 'attachment; filename="fixgw-recent.log"')])
            if path == "/api/log":
                return self._json(reader.log(*self._log_query(query)))
            return self._reply(404, "Not found.\n")

        do_HEAD = do_GET

        def _refuse(self):
            # Read-only: no method but GET and HEAD, on any path, and the
            # body is never read.
            self.close_connection = True
            return self._reply(405, "Read-only: GET only.\n", extra=[("Allow", "GET, HEAD")])

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _refuse

    return Handler


class Plugin(plugin.PluginBase):
    def __init__(self, name, config, config_meta):
        super().__init__(name, config, config_meta)
        self.status = OrderedDict()
        self.allow = lanserver.parse_allow(config.get("allow"), self.log)
        self.address = (config.get("host", ""), int(config.get("port", PORT)))
        self.reader = Reader(os.path.expanduser(str(config.get("pack_status") or PACK_STATUS)),
                             profile_path=os.path.expanduser(str(config.get("profile") or PROFILE)),
                             ident=str(config.get("aircraft_ident") or ""))
        self.server = None

    def run(self):
        # Bound here, so a port in use fails the start; served by the
        # PluginBase worker.
        self.server = lanserver.Server(self.address, make_handler(self.reader, self.log), self.allow, self.log,
                                       NAME, MAX_CONNECTIONS)
        lanserver.register(NAME, TITLE, self.server)
        super().run()

    def loop_body(self):
        self.server.serve_forever(poll_interval=0.5)

    def stop(self):
        lanserver.unregister(NAME)
        self.stopping.set()
        thread = getattr(self, "thread", None)
        try:
            # shutdown() waits for serve_forever, so only while it can run.
            if self.server is not None and thread is not None and thread.is_alive():
                self.server.shutdown()
            super().stop()
        finally:
            if self.server is not None:
                self.server.server_close()

    def get_status(self):
        self.status["Listening"] = "%s:%d" % (self.address[0] or "*", self.server.server_address[1]) \
            if self.server else "no"
        self.status["Pack status file"] = "found" if os.path.exists(self.reader.pack_path) else "not on this box"
        self.status["Aircraft profile"] = "found" if os.path.exists(self.reader.profile_path) else "not on this box"
        self.status["Connections dropped"] = self.server.dropped if self.server else 0
        return self.status
