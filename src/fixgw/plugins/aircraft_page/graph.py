#  SPDX-License-Identifier: GPL-2.0-or-later
#
# The aircraft as nodes and edges (WEB1b, AER-7816, fix-gateway#445).
#
# A pure function from what the aircraft page already reads -- the status
# document, the writer registry, the engine and tank counts with those keys'
# values, and the delivered aircraft profile when there is one -- to a
# nodes-and-edges document.  The page draws it (diagram.py) and serves it as
# JSON, so the configurator can draw the same graph from its own copy of the
# profile.  Nothing here reads the database or a file, so the configurator's
# port of it needs only these inputs.
#
# Every edge is one the inputs state.  A device's edge to a tank or engine
# is a key it has written; a feed edge is one the profile lists.  With no
# profile there are no feed edges, and the document says why.
"""fixgw.plugins.aircraft_page.graph: the aircraft's node diagram as data."""

from collections import OrderedDict

API_VERSION = 1
FLAGS = ("old", "bad", "fail", "secfail")
#: The plugin module that carries CAN-FIX; its writers are `canfix:0xNN`.
CANFIX = "canfix"
GATEWAY = "gateway"
BUS = "bus:canfix"


def engine_keys(n, cylinders):
    return ["TACH%d" % n] + ["CHT%d%d" % (n, c) for c in range(1, cylinders + 1)]


def tank_keys(n):
    return ["FUELQ%d" % n]


def instrument_keys(counts):
    """The keys build() needs values for, from the database's counts."""
    keys = []
    for e in range(1, counts.get("engines", 0) + 1):
        keys.extend(engine_keys(e, counts.get("cylinders", 0)))
    for t in range(1, counts.get("tanks", 0) + 1):
        keys.extend(tank_keys(t))
    return keys


def _owner(writer):
    """The plugin module behind a writer: `canfix` for `canfix:0x12`."""
    return writer.partition(":")[0]


def _reading(key, name, values, writers):
    v = values.get(key)
    if v is None:
        return OrderedDict([("key", key), ("name", name), ("present", False), ("written", False),
                            ("value", None), ("units", None), ("flags", [])])
    return OrderedDict([("key", key), ("name", name), ("present", True), ("written", key in writers),
                        ("value", v.get("value")), ("units", v.get("units")),
                        ("flags", [f for f in FLAGS if v.get(f)])])


def _fuel_tanks(profile):
    """[(slot, label, role, id, feeds)] from a profile, and a reason when it
    carries none.  *profile* is the whole profile document (`meta.fuel`) or
    the fuel object itself.  Feeds are [("engine", n)] or [("tank", id)]."""
    if not isinstance(profile, dict):
        return None, "the aircraft profile is not a JSON object"
    fuel = profile.get("meta", {}).get("fuel") if isinstance(profile.get("meta"), dict) else profile
    if fuel is None or fuel == profile and "tanks" not in fuel and "schema" not in fuel:
        return None, "the aircraft profile has no fuel system"
    if isinstance(fuel, list):
        fuel = {"schema": 1, "tanks": fuel}
    if not isinstance(fuel, dict) or not isinstance(fuel.get("tanks"), list):
        return None, "the aircraft profile's fuel system has no tank list"
    schema = fuel.get("schema", 2)
    tanks = []
    if schema == 1:
        # Positional: entry t-1 is tank t, feeds is "", "E<n>" or "T<n>".
        for i, t in enumerate(fuel["tanks"]):
            if not isinstance(t, dict):
                continue
            f = t.get("feeds")
            feeds = []
            if isinstance(f, str) and len(f) > 1 and f[0] in "ET" and f[1:].isdigit():
                feeds = [("engine", int(f[1:]))] if f[0] == "E" else [("tank", "T%s" % f[1:])]
            tanks.append((i + 1, None, t.get("role"), "T%d" % (i + 1), feeds))
        return tanks, None
    if schema != 2:
        return None, "the aircraft profile's fuel schema %r is not one this page reads" % (schema,)
    for t in fuel["tanks"]:
        if not isinstance(t, dict) or not isinstance(t.get("slot"), int) or isinstance(t.get("slot"), bool):
            continue
        feeds = []
        for f in t.get("feeds") or []:
            if not isinstance(f, dict):
                continue
            if f.get("to") == "engine" and isinstance(f.get("n"), int):
                feeds.append(("engine", f["n"]))
            elif f.get("to") == "tank" and isinstance(f.get("id"), str):
                feeds.append(("tank", f["id"]))
        label = t.get("label") if isinstance(t.get("label"), str) and t.get("label").strip() else None
        role = t.get("role") if isinstance(t.get("role"), str) else None
        tanks.append((t["slot"], label, role, t.get("id"), feeds))
    return tanks, None


def build(status, writers, counts, values, profile=None, profile_reason=None):
    """The graph document.

    *status* is the read API's `/api/status` document; a plugin's
    `writes_as` names the module its writes are attributed to, and the
    plugin's own name stands in when it is absent.  *writers* is
    `database.writers()`.  *counts* is `{"engines", "cylinders", "tanks"}`.
    *values* maps each of `instrument_keys(counts)` the database has to
    `{"value", "units", "old", "bad", "fail", "secfail"}`.  *profile* is
    the delivered aircraft profile, or None with *profile_reason*."""
    nodes = OrderedDict()
    edges = []
    notes = []

    def node(id_, kind, label, **extra):
        n = OrderedDict([("id", id_), ("kind", kind), ("label", label)])
        n.update(extra)
        n.setdefault("keys", [])
        nodes[id_] = n
        return n

    def edge(a, b, kind):
        e = OrderedDict([("from", a), ("to", b), ("kind", kind)])
        if e not in edges:
            edges.append(e)

    node(GATEWAY, "gateway", "fix-gateway %s" % status.get("version", ""))

    # Each key's writers, grouped by the module behind them.
    by_module = {}
    for key, ws in writers.items():
        for w in ws:
            by_module.setdefault(_owner(w), set()).add(key)

    # (1) Devices: every plugin, running, stopped, or failed to load.
    modules = {}
    for p in status.get("plugins", []):
        module = p.get("writes_as") or p["name"]
        keys = sorted(by_module.get(module, ()))
        node("plugin:" + p["name"], "plugin", p["name"], state="running" if p.get("running") else "stopped",
             writes_as=module, keys=keys)
        modules.setdefault(module, []).append("plugin:" + p["name"])
        edge(GATEWAY, "plugin:" + p["name"], "runs")
    for f in status.get("load_failures", []):
        node("plugin:" + f["name"], "plugin", f["name"], state="failed", writes_as=None, error=f.get("error"))
        edge(GATEWAY, "plugin:" + f["name"], "runs")
    for module in sorted(set(by_module) - set(modules)):
        notes.append("%s wrote keys but no loaded plugin writes as it" % module)

    # (2) The CAN-FIX bus, one child per node id that has written a key.
    can_nodes = OrderedDict()
    for key, ws in sorted(writers.items()):
        for w in ws:
            module, _, sender = w.partition(":")
            if module == CANFIX and sender:
                can_nodes.setdefault(sender, set()).add(key)
    if CANFIX in modules or can_nodes:
        node(BUS, "bus", "CAN-FIX bus", keys=sorted(set().union(*can_nodes.values()) if can_nodes else ()))
        for p in modules.get(CANFIX, []):
            edge(p, BUS, "bus")

        def order(sender):
            try:
                return (0, int(sender, 16), sender)
            except ValueError:
                return (1, 0, sender)

        for sender in sorted(can_nodes, key=order):
            node("canfix:" + sender, "canfix_node", "Node " + sender, keys=sorted(can_nodes[sender]))
            edge(BUS, "canfix:" + sender, "member")

    def sources(key):
        """The nodes behind a key's writes: a CAN-FIX node for its frames,
        the plugin for the rest."""
        out = []
        for w in writers.get(key, []):
            module, _, sender = w.partition(":")
            if module == CANFIX and sender:
                out.append("canfix:" + sender)
            else:
                out.extend(modules.get(module, []))
        return out

    # (3) Engines and tanks from the database's counts, with their values.
    cylinders = counts.get("cylinders", 0)
    for e in range(1, counts.get("engines", 0) + 1):
        keys = engine_keys(e, cylinders)
        readings = [_reading(keys[0], "RPM", values, writers)] + [
            _reading(k, "CHT %d" % c, values, writers) for c, k in enumerate(keys[1:], 1)]
        node("engine:%d" % e, "engine", "Engine %d" % e, keys=keys, values=readings)
        for k in keys:
            for s in sources(k):
                edge(s, "engine:%d" % e, "writes")
    tanks = counts.get("tanks", 0)
    for t in range(1, tanks + 1):
        keys = tank_keys(t)
        node("tank:%d" % t, "tank", "Tank %d" % t, role=None, keys=keys,
             values=[_reading(keys[0], "Quantity", values, writers)])
        for s in sources(keys[0]):
            edge(s, "tank:%d" % t, "writes")

    # (4) Feed paths, roles and labels: only from the delivered profile.
    fuel = OrderedDict([("delivered", False), ("note", None)])
    if profile is None:
        fuel["note"] = "Feed paths not delivered: %s." % (profile_reason or "no aircraft profile on this box")
    else:
        listed, reason = _fuel_tanks(profile)
        if listed is None:
            fuel["note"] = "Feed paths not delivered: %s." % reason
        else:
            fuel["delivered"] = True
            slot_of = {}
            for slot, label, role, tid, _ in listed:
                if not 1 <= slot <= tanks:
                    notes.append("the profile's tank %s is in slot %d, past this gateway's %d tanks; not drawn" % (
                        label or tid, slot, tanks))
                    continue
                slot_of[tid] = slot
                n = nodes["tank:%d" % slot]
                if label:
                    n["label"] = label
                n["role"] = role
            for slot, label, role, tid, feeds in listed:
                if tid not in slot_of:
                    continue
                for to, ref in feeds:
                    if to == "engine" and "engine:%d" % ref in nodes:
                        edge("tank:%d" % slot, "engine:%d" % ref, "feeds")
                    elif to == "tank" and ref in slot_of and slot_of[ref] != slot:
                        edge("tank:%d" % slot, "tank:%d" % slot_of[ref], "feeds")
                    else:
                        notes.append("the profile's feed from tank %s to %s %s has no node here; not drawn" % (
                            label or tid, to, ref))
            if not any(feeds for *_, feeds in listed):
                fuel["note"] = "The aircraft profile lists no feed paths."

    return OrderedDict([("api", API_VERSION), ("nodes", list(nodes.values())), ("edges", edges),
                        ("fuel", fuel), ("notes", notes)])
