#  SPDX-License-Identifier: GPL-2.0-or-later
#
# The node diagram drawn as inline SVG (WEB1b, AER-7816, fix-gateway#445).
#
# Drawn on the server from graph.build()'s document, so the page needs no
# script and no library.  Top to bottom: the gateway's plugins, the CAN-FIX
# bus with a box per node, then the tanks above the engines.  Every box is a
# link to its keys in the key table.  A device's writes to a tank or engine
# are named inside that box ("from Node 0x12") rather than drawn as lines,
# which would cross the bus; the feed paths are the only arrows.
#
# Colour says only what the bus or the status already says: a plugin
# running, stopped or failed to load, and a value's quality flags.  No band
# or threshold is drawn.
"""fixgw.plugins.aircraft_page.diagram: the node diagram as inline SVG."""

import html
import math
import urllib.parse

#: The drawing's width in SVG units; it scales to the screen.
WIDTH = 360
PAD = 6
GAP = 6
LINE = 12
COLS = 3
#: Plugin boxes for each state: (fill, stroke, dash).
STATE_STYLE = {"running": ("#e3f2e3", "#2a7a2a", ""), "stopped": ("#fbe3e3", "#a00", ""),
               "failed": ("#fbe3e3", "#a00", ' stroke-dasharray="4 3"')}
PLAIN = ("#f2f2f2", "#555", "")
BAD = "#a00"


def _e(v):
    return html.escape(str(v), quote=True)


def _fit(text, width, size=10):
    """*text* cut to what fits *width* at font *size*, sans serif."""
    room = max(3, int(width / (size * 0.58)))
    text = str(text)
    return text if len(text) <= room else text[:room - 1] + "…"


def _number(v, places):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    return "%.*f" % (places, v)


def _reading(r, places):
    """(text, flagged) for one value: the number, or "no data" for a key no
    plugin has written or this database lacks."""
    if not r["present"]:
        return "not in database", False
    if not r["written"]:
        return "no data", False
    return _number(r["value"], places), bool(r["flags"])


def _flag_text(flags):
    return " ".join(f.upper() for f in flags)


class _Svg:
    def __init__(self):
        self.parts = []

    def box(self, x, y, w, h, href, style, lines, title):
        fill, stroke, dash = style
        self.parts.append('<a href="%s"><title>%s</title>' % (_e(href), _e(title)))
        self.parts.append('<rect x="%g" y="%g" width="%g" height="%g" rx="4" fill="%s" stroke="%s"%s/>' % (
            x, y, w, h, fill, stroke, dash))
        for i, line in enumerate(lines):
            self.text(x + 5, y + 13 + i * LINE, line, w - 10)
        self.parts.append("</a>")

    def text(self, x, y, line, width, anchor="start"):
        """*line* is text, or [(text, bold, colour)] runs."""
        runs = [(line, False, None)] if isinstance(line, str) else line
        room = width
        out = []
        for text, bold, colour in runs:
            size = 10
            text = _fit(text, room, size)
            room -= len(text) * size * 0.58
            attrs = (' font-weight="700"' if bold else "") + (' fill="%s"' % colour if colour else "")
            out.append("<tspan%s>%s</tspan>" % (attrs, _e(text)))
            if room <= 0:
                break
        self.parts.append('<text x="%g" y="%g" font-size="10" text-anchor="%s">%s</text>' % (
            x, y, anchor, "".join(out)))

    def line(self, x1, y1, x2, y2, stroke="#333", width=1.5, arrow=False):
        self.parts.append('<line x1="%g" y1="%g" x2="%g" y2="%g" stroke="%s" stroke-width="%g"/>' % (
            x1, y1, x2, y2, stroke, width))
        if arrow:
            self.head(x1, y1, x2, y2)

    def path(self, points, arrow=False):
        self.parts.append('<polyline points="%s" fill="none" stroke="#333" stroke-width="1.5"/>' % " ".join(
            "%g,%g" % p for p in points))
        if arrow:
            self.head(*points[-2], *points[-1])

    def head(self, x1, y1, x2, y2, size=6):
        """An arrowhead at (x2, y2), pointing away from (x1, y1).  Drawn,
        not a marker: a marker is referenced through url(), and the page
        refers to nothing."""
        a = math.atan2(y2 - y1, x2 - x1)
        pts = [(x2, y2)] + [(x2 - size * math.cos(a + d), y2 - size * math.sin(a + d)) for d in (0.45, -0.45)]
        self.parts.append('<polygon points="%s" fill="#333"/>' % " ".join("%g,%g" % p for p in pts))

    def heading(self, y, text, x=PAD, anchor="start"):
        self.parts.append('<text x="%g" y="%g" font-size="11" font-weight="700" text-anchor="%s">%s</text>' % (
            x, y, anchor, _e(text)))


def _grid(count, cols, y, h, gap=GAP, width=WIDTH - 2 * PAD):
    """[(x, y, w)] for *count* boxes, *cols* to a row, *gap* between rows."""
    w = (width - (cols - 1) * GAP) / cols
    return [(PAD + (i % cols) * (w + GAP), y + (i // cols) * (h + gap), w) for i in range(count)]


def _rows(count, cols, h, gap=GAP):
    return math.ceil(count / cols) * (h + gap) if count else 0


def _href(node_id):
    return "/keys?node=" + urllib.parse.quote(node_id, safe="")


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _tank_lines(n, writes):
    r = n["values"][0]
    text, flagged = _reading(r, 1)
    value = [("%s %s" % (text, r["units"] or "") if r["written"] else text, False, BAD if flagged else None)]
    if flagged:
        value.append((" " + _flag_text(r["flags"]), True, BAD))
    return [[(n["label"], True, None)], "%s%s" % (n["role"] + ", " if n.get("role") else "", r["key"]), value,
            "from " + ", ".join(writes) if writes else ""]


def _engine_lines(n, writes):
    vals = n["values"]
    rpm, flagged = _reading(vals[0], 0)
    lines = [[(n["label"], True, None)],
             [("RPM ", False, None), (rpm, False, BAD if flagged else None),
              (" " + _flag_text(vals[0]["flags"]) if flagged else "", True, BAD)]]
    cht = vals[1:]
    for i in range(0, len(cht), 6):
        runs = [("CHT " if i == 0 else "    ", False, None)]
        for r in cht[i:i + 6]:
            text, flagged = _reading(r, 0)
            runs.append(("%s " % (text if r["written"] else "-"), False, BAD if flagged else None))
        lines.append(runs)
    flags = sorted({f for r in cht if r["written"] for f in r["flags"]}, key=FLAG_ORDER.index)
    if flags:
        lines.append([("CHT flags: " + _flag_text(flags), True, BAD)])
    if writes:
        lines.append("from " + ", ".join(writes))
    return lines


FLAG_ORDER = ["old", "bad", "fail", "secfail"]


def render(graph):
    """The diagram as an <svg> element."""
    nodes = graph["nodes"]
    by_id = {n["id"]: n for n in nodes}
    svg = _Svg()
    y = PAD + 10
    centre = {}

    # Who writes each tank and engine, named in its box.
    writes = {}
    for e in graph["edges"]:
        if e["kind"] == "writes":
            writes.setdefault(e["to"], []).append(by_id[e["from"]]["label"])

    # The gateway and its plugins; the CAN-FIX plugins last, above the bus.
    gateway = by_id["gateway"]
    plugins = [n for n in nodes if n["kind"] == "plugin"]
    bus_feeders = [e["from"] for e in graph["edges"] if e["kind"] == "bus"]
    plugins.sort(key=lambda n: n["id"] in bus_feeders)
    svg.heading(y, "%s, %s" % (gateway["label"], _plural(len(plugins), "plugin")))
    y += 6
    h = 2 * LINE + 6
    for n, (x, by, w) in zip(plugins, _grid(len(plugins), COLS, y, h)):
        state = n["state"]
        detail = {"running": "running, " + _plural(len(n["keys"]), "key"), "stopped": "STOPPED",
                  "failed": "FAILED TO LOAD"}[state]
        svg.box(x, by, w, h, _href(n["id"]), STATE_STYLE[state],
                [[(n["label"], True, None)], [(detail, False, None if state == "running" else BAD)]],
                n.get("error") or "%s: %s" % (n["label"], state))
        centre[n["id"]] = (x + w / 2, by + h)
    if not plugins:
        svg.text(PAD, y + LINE, "No plugin is loaded.", WIDTH)
        y += LINE + GAP
    y += _rows(len(plugins), COLS, h) + 8

    # The CAN-FIX bus: a bar, a spine down its left edge, and a branch above
    # each row of nodes with a drop to each node.
    bus = by_id.get("bus:canfix")
    if bus:
        can = [n for n in nodes if n["kind"] == "canfix_node"]
        # The heading sits beside the first drop from a CAN-FIX plugin, not
        # across it.
        drops = [centre[f] for f in bus_feeders if f in centre]
        title = "CAN-FIX bus, %s seen" % _plural(len(can), "node")
        if not drops:
            svg.heading(y + 4, title)
        elif drops[0][0] < WIDTH / 2:
            svg.heading(y + 4, title, drops[0][0] + 6)
        else:
            svg.heading(y + 4, title, drops[0][0] - 6, "end")
        y += 14
        for cx, bottom in drops:
            svg.line(cx, bottom, cx, y)
        svg.parts.append('<a href="%s"><title>Every key a CAN-FIX node writes</title>'
                         '<rect x="%g" y="%g" width="%g" height="5" fill="#333"/></a>' % (
                             _e(_href(bus["id"])), PAD, y - 2, WIDTH - 2 * PAD))
        bar = y
        y += 14
        if not can:
            svg.text(PAD, y + 2, "No CAN-FIX node has written a key yet.", WIDTH - 2 * PAD)
            y += LINE
        gap = 16
        cells = _grid(len(can), COLS, y, h, gap)
        for by in sorted({c[1] for c in cells}):
            if by != y:
                svg.line(PAD + 1, bar, PAD + 1, by - 8, width=2)
                svg.line(PAD + 1, by - 8, WIDTH - PAD - 20, by - 8, width=2)
        for n, (x, by, w) in zip(can, cells):
            svg.line(x + w / 2, bar if by == y else by - 8, x + w / 2, by, width=1)
            svg.box(x, by, w, h, _href(n["id"]), PLAIN, [[(n["label"], True, None)], _plural(len(n["keys"]), "key")],
                    "%s: %s" % (n["label"], ", ".join(n["keys"])))
        y += _rows(len(can), COLS, h, gap) + 4

    # Fuel and engines: tanks above the engines, feed paths as arrows.
    tanks = [n for n in nodes if n["kind"] == "tank"]
    engines = [n for n in nodes if n["kind"] == "engine"]
    feeds = [e for e in graph["edges"] if e["kind"] == "feeds"]
    if tanks or engines:
        svg.heading(y + 4, "Fuel and engines")
        y += 10
        note = graph["fuel"]["note"]
        if note:
            wrapped = _wrap(note, WIDTH - 2 * PAD)
            for i, chunk in enumerate(wrapped):
                svg.text(PAD, y + 8 + i * LINE, [(chunk, False, "#555")], WIDTH - 2 * PAD)
            y += len(wrapped) * LINE + 2
        boxes = {}
        th = 4 * LINE + 2
        for n, (x, by, w) in zip(tanks, _grid(len(tanks), COLS, y, th)):
            svg.box(x, by, w, th, _href(n["id"]), PLAIN, _tank_lines(n, writes.get(n["id"])),
                    "%s (%s)" % (n["label"], n["keys"][0]))
            boxes[n["id"]] = (x, by, w, th)
        y += _rows(len(tanks), COLS, th)
        # Tank-to-tank feeds run in lanes under the tanks, one lane each.
        tank_tank = [e for e in feeds if e["to"].startswith("tank:")]
        lanes = {id(e): y + 4 + 8 * i for i, e in enumerate(tank_tank)}
        y += 8 * len(tank_tank) + (22 if engines else 0)
        cols = 2 if len(engines) > 1 else 1
        lines = [_engine_lines(n, writes.get(n["id"])) for n in engines]
        eh = max((len(x) for x in lines), default=0) * LINE + 6
        for n, ls, (x, by, w) in zip(engines, lines, _grid(len(engines), cols, y, eh)):
            svg.box(x, by, w, eh, _href(n["id"]), PLAIN, ls, "%s (%s)" % (n["label"], ", ".join(n["keys"])))
            boxes[n["id"]] = (x, by, w, eh)
        y += _rows(len(engines), cols, eh)
        for e in feeds:
            a, b = boxes.get(e["from"]), boxes.get(e["to"])
            if not a or not b:
                continue
            if e["to"].startswith("engine:"):
                svg.line(a[0] + a[2] / 2, a[1] + a[3], b[0] + b[2] / 2, b[1], arrow=True)
            else:
                ly, x1, x2 = lanes[id(e)], a[0] + a[2] * 0.3, b[0] + b[2] * 0.7
                svg.path([(x1, a[1] + a[3]), (x1, ly), (x2, ly), (x2, b[1] + b[3])], arrow=True)
    for note in graph["notes"]:
        for chunk in _wrap("Note: " + note, WIDTH - 2 * PAD):
            y += LINE
            svg.text(PAD, y, [(chunk, False, "#555")], WIDTH - 2 * PAD)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="100%%" '
            'font-family="sans-serif" role="img" aria-label="The aircraft\'s node diagram">%s</svg>' % (
                WIDTH, math.ceil(y + PAD + 4), "".join(svg.parts)))


def _wrap(text, width, size=10):
    room = max(10, int(width / (size * 0.58)))
    out, line = [], ""
    for word in str(text).split():
        if line and len(line) + 1 + len(word) > room:
            out.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        out.append(line)
    return out
