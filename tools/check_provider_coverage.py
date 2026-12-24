#!/usr/bin/env python3
"""Does an install feed what its outputs need?  (PROV1, AER-7016)

Joins the two halves of src/fixgw/database/writers.yaml for one install: for
each enabled module that the register lists as a reader, each key it
`requires` that no enabled module writes, and that no declared substitute
covers.  EFB5 and EFB5b found gdl90_out's need for GPS_ACCURACY_HORIZ and
GPS_ACCURACY_VERTICAL by bench trial on an iPad, because the xplane provider
writes neither; this prints both from the config alone.

The install is a preferences file: its `enabled:` block, laid over the
shipped preferences.yaml as the gateway lays preferences.yaml.custom over it.
A plugin's settings come from the connection file its `includes:` names, in
the preferences file's own directory when that has one, else the shipped one.

Who counts as a writer: an enabled module under `writers` or `sim` (a
simulator stands in for the source on a bench), and the panel (`pyefis`)
when NETFIX is enabled, since the panel reaches the bus through it.  A relay
never originates a value.  A compute output counts as written when compute
is enabled; its own missing inputs are listed under compute.

A substitute covers a key when it is a key with an enabled writer, or a
setting the install sets.  It is a note, never silence: the output then
carries a value its source did not report, and the tool says so.  A setting
standing in while a live (non-sim) writer writes the position, LAT and LONG,
is a warning instead, and exits 1 as a gap does: the setting then speaks for
a real receiver that never reported it (BRF42).  A navigator's position is
its own GPS receiver's fix, so navigator_adapter counts as live.

A position group key (LAT, TALT, GPS_ACCURACY_HORIZ, ...) is the position
select's copy of a slot (SRC5a), so its writers are its slot keys' writers:
compute writing GPS_ACCURACY_HORIZ covers nothing a source never wrote.

Usage:
    python tools/check_provider_coverage.py PREFERENCES       # gaps and warnings;
                                                              # exit 1 if any
    python tools/check_provider_coverage.py PREFERENCES --reader gdl90_out
    python tools/check_provider_coverage.py --all --reader gdl90_out
                                     # every key gdl90_out reads, and every
                                     # writer of it with its datum

The register is a design record: the gateway never loads it, and nothing
here changes what the gateway does.
"""
import argparse
import copy
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_key_writers as ckw  # noqa: E402

ROOT = ckw.ROOT
SHIPPED = os.path.join("src", "fixgw", "config")
PANEL_LINK = "NETFIX"
# The keys a live receiver writes; a setting never stands in beside one.
POSITION = ("LAT", "LONG")


def merge(base, over):
    """The gateway's merge_dict: nested mappings merge, anything else replaces."""
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = copy.deepcopy(v)
    return base


def load_install(prefs_path, root=ROOT):
    """(preferences, config dir) for an install's preferences file."""
    shipped = os.path.join(root, SHIPPED)
    prefs = ckw.load_yaml(shipped, "preferences.yaml")
    d = os.path.dirname(os.path.abspath(prefs_path))
    own = os.path.join(d, "preferences.yaml")
    if os.path.abspath(prefs_path) != own and os.path.exists(own):
        merge(prefs, ckw.load_yaml(d, "preferences.yaml"))
    with open(prefs_path) as f:
        merge(prefs, yaml.safe_load(f) or {})
    return prefs, d


def connections(prefs, config_dir, root=ROOT):
    """module -> (load flag or True, settings), from every connection file
    the preferences' `includes:` names."""
    shipped = os.path.join(root, SHIPPED)
    out = {}
    for rel in sorted(set((prefs.get("includes") or {}).values())):
        path = os.path.join(config_dir, rel)
        if not os.path.exists(path):
            path = os.path.join(shipped, rel)
        if not os.path.exists(path):
            continue
        with open(path) as f:
            for entry in (yaml.safe_load(f) or {}).values():
                if isinstance(entry, dict) and str(entry.get("module", "")).startswith("fixgw.plugins."):
                    out.setdefault(entry["module"].split(".")[2], (entry.get("load"), entry))
    return out


def enabled_modules(prefs, conns):
    flags = prefs.get("enabled") or {}
    on = set()
    for m, (load, _cfg) in conns.items():
        if load is True or (isinstance(load, str) and flags.get(load) is True):
            on.add(m)
    if flags.get(PANEL_LINK) is True:
        on.add(ckw.PANEL)
    return on


def writers_of(e):
    """Every module that originates the key: live, panel and sim, not relays."""
    w = set(e.get("writers") or []) | set(e.get("sim") or [])
    if e.get("pyefis"):
        w.add(ckw.PANEL)
    return w


def slot_keys(key):
    """A position group key's slot keys, else the key alone (SRC5a)."""
    if key in ckw.POSITION_GROUP:
        return [ckw.slot_key(n, key) for n in range(1, ckw.POSITION_SLOTS + 1)]
    return [key]


def originators(register, key):
    """Every module that originates the key, through the position slots."""
    return set().union(*(writers_of(register.get(k) or {}) for k in slot_keys(key)))


def setting_set(cfg, name):
    v = (cfg or {}).get(name)
    return v is not None and v != ""


def coverage(register, catalog, on, settings, reader=None):
    """[(reader, key, row)] for every enabled reader's key, `row` a dict:
    need, writers (enabled), elsewhere (all writers), substitute, covered_by
    ('writer', 'substitute' or None), note, and live_position: the enabled
    live writers of the position when a setting is the substitute."""
    live = sorted(set().union(*(set((register.get(s) or {}).get("writers") or [])
                                for k in POSITION for s in slot_keys(k))) & on)
    rows = []
    for key, e in sorted(register.items()):
        for m, cell in sorted((e.get("readers") or {}).items()):
            if m not in on or (reader and m != reader):
                continue
            need, note = ckw.parse_cell(cell)
            here = sorted(originators(register, key) & on)
            sub_cell = (e.get("substitute") or {}).get(m)
            sub, sub_note, sub_ok, setting = None, "", False, False
            if sub_cell:
                sub, sub_note = ckw.substitute_of(sub_cell), ckw.parse_cell(sub_cell)[1]
                if sub in catalog:
                    sub_ok = bool(originators(register, sub) & on)
                else:
                    sub_ok = setting = setting_set(settings.get(m), sub)
            covered = "writer" if here else ("substitute" if sub_ok else None)
            rows.append((m, key, dict(need=need[0], note=note, writers=here,
                                      elsewhere=sorted(originators(register, key)), substitute=sub,
                                      substitute_note=sub_note, covered_by=covered,
                                      live_position=live if covered == "substitute" and setting else [])))
    return rows


def gaps(rows):
    """{reader: [key, ...]} for each `requires` key nothing covers."""
    out = {}
    for m, key, r in rows:
        if r["need"] == "requires" and r["covered_by"] is None:
            out.setdefault(m, []).append(key)
    return out


def warnings(rows):
    """[(reader, key)] where a setting stands in beside a live position writer."""
    return [(m, key) for m, key, r in rows if r["live_position"]]


def datum_of(register, key, m):
    """The datum a writer declares for the key, or ''."""
    for k in slot_keys(key):
        d = (register.get(k) or {}).get("datum")
        if isinstance(d, dict) and m in d:
            return ckw.parse_cell(d[m])[0][0]
    return ""


def report(rows, register, show_all=False):
    """The gaps, the substitutes in effect, and with `show_all` one line per
    key read: the writers, enabled ones if any, with their datums."""
    lines = []
    g = gaps(rows)
    by = {(m, key): r for m, key, r in rows}
    for m in sorted(g):
        lines.append("%s requires, and no enabled module writes:" % m)
        for key in g[m]:
            r = by[(m, key)]
            elsewhere = ", ".join(r["elsewhere"]) or "nothing shipped"
            sub = ("; its substitute %s does not cover it here" % r["substitute"]) if r["substitute"] else ""
            lines.append("  %-24s written by: %s%s" % (key, elsewhere, sub))
    for m, key, r in rows:
        if r["live_position"]:
            lines.append("warning: %s %s has no enabled writer; the setting %s stands in, but %s writes "
                         "a live position, so the setting speaks for a real receiver (%s)"
                         % (m, key, r["substitute"], ", ".join(r["live_position"]), r["substitute_note"]))
        elif r["covered_by"] == "substitute":
            lines.append("note: %s %s has no enabled writer; %s stands in (%s)"
                         % (m, key, r["substitute"], r["substitute_note"]))
    if show_all:
        for m, key, r in rows:
            ws = r["writers"] if r["writers"] else r["elsewhere"]
            shown = ", ".join(w + (" (%s)" % datum_of(register, key, w) if datum_of(register, key, w) else "")
                              for w in ws)
            sub = (" | substitute %s" % r["substitute"]) if r["substitute"] else ""
            lines.append("%s %s %s: %s%s" % (m, r["need"], key, shown or "no writer", sub))
    if not g:
        lines.append("no gaps")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("preferences", nargs="?", help="an install's preferences.yaml(.custom)")
    ap.add_argument("--reader", help="only this reader, with every key it reads")
    ap.add_argument("--all", action="store_true",
                    help="every module enabled: what each reader reads, and every writer of it")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args()
    if not a.preferences and not a.all:
        ap.error("give a preferences file, or --all")
    catalog = ckw.load_catalog(a.root)
    register = ckw.load_yaml(a.root, ckw.REGISTER)
    if a.all:
        prefs = ckw.load_yaml(os.path.join(a.root, SHIPPED), "preferences.yaml")
        conns = connections(prefs, os.path.join(a.root, SHIPPED), a.root)
        on = set(conns) | {ckw.PANEL}
    else:
        prefs, d = load_install(a.preferences, a.root)
        conns = connections(prefs, d, a.root)
        on = enabled_modules(prefs, conns)
    settings = {m: cfg for m, (_load, cfg) in conns.items()}
    rows = coverage(register, catalog, on, settings, a.reader)
    print(report(rows, register, show_all=bool(a.reader)))
    return 1 if gaps(rows) or warnings(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
