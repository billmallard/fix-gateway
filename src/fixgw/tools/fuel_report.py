#!/usr/bin/env python3
#  SPDX-License-Identifier: GPL-2.0-or-later
"""Fuel flow calibration report from the fuel plugin's calibration log.

FUELC7 (fix-gateway#482, AER-8132).  The ``fuel`` plugin appends one line to
``fuel_log.jsonl`` at every fuel load (``doc/plugins/fuel.md``, "The
calibration log").  This tool pairs each fill with the previous fill to the
same level and prints the burn the gateway counted between them
(``FUELUSED``).  Given the gallons the pump delivered at the closing fill, it
prints the ratio of the fuel actually burned to ``FUELUSED``: the K-factor
correction to make at the flow source (brief D4, ``doc/fuel_computer.md``
section 4).  It reads the log only, and writes no key and no config.

Usage:
    python -m fixgw.tools.fuel_report fuel_log.jsonl
    python -m fixgw.tools.fuel_report fuel_log.jsonl --pumped 3=9.8 --pumped 4=10.4
    python -m fixgw.tools.fuel_report fuel_log.jsonl --pumped 3=9.8 --k-factor 68000

The procedure is in ``doc/plugins/fuel.md``, "Calibrating the flow (the
K-factor)".
"""

import argparse
import datetime
import json
import sys

# The verbs that state a level the pilot can fill back to.  TANKS is the
# sensors' reading, so it is never a level to calibrate against.
LEVEL_VERBS = ("FULL", "TABS", "SET")
ABSOLUTE_VERBS = LEVEL_VERBS + ("TANKS",)
# Two loads are the same level when they differ by less than the log's
# rounding could explain plus a pump's last digit.
SAME_LEVEL_GAL = 0.05

GAP_NOTE = ("The log records no gaps or restarts.  Leave out any interval in which "
            "FUELREM read bad (GAP, or RESTORED after a restart): its FUELUSED is short.")


class ReportError(Exception):
    pass


class Interval:
    """The fuel burned between two fills to the same level."""

    def __init__(self, number, opened, closed, added):
        self.number = number
        self.opened = opened
        self.closed = closed
        # FUELUSED at the closing fill: the burn since the opening fill.
        self.used = closed["used"]
        # Partial fills (ADD) in between.  Their fuel is burned too, but the
        # closing fill does not have to replace it.
        self.added = added
        self.pumped = None
        self.skip = None
        if closed.get("usable") is False:
            self.skip = "@START load fell inside an earlier run"
        elif self.used <= 0.0:
            self.skip = "no burn counted"

    @property
    def level(self):
        return "%s %.1f" % (self.closed["verb"], self.closed["load"])

    @property
    def expect_pump(self):
        """What the pump should deliver at the closing fill if FUELUSED were
        exact."""
        return self.used - self.added

    @property
    def ratio(self):
        """Fuel burned (pumped plus added) over FUELUSED, or None."""
        if self.pumped is None or self.skip:
            return None
        return (self.pumped + self.added) / self.used


def read_log(lines):
    """The log's entries, in order, and a list of (line number, reason) for
    each line that is not one."""
    entries, bad = [], []
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
            verb = str(e["verb"]).upper()
            entry = dict(e, verb=verb, used=float(e["used"]), load=float(e["load"]))
        except (ValueError, KeyError, TypeError) as x:
            bad.append((n, "not a log entry (%s)" % x.__class__.__name__))
            continue
        if verb not in ABSOLUTE_VERBS and verb != "ADD":
            bad.append((n, "unknown verb %r" % verb))
            continue
        entries.append(entry)
    return entries, bad


def intervals(entries):
    """Every fill-to-the-same-level interval, numbered from 1 in log order.
    The numbers depend only on what came before, so they stay put as the log
    grows."""
    out = []
    opened = None      # the last absolute load
    prev_load = None   # the load after the previous entry
    added = 0.0
    for e in entries:
        if e["verb"] == "ADD":
            if opened is not None:
                # An ADD entry's load is the load after the top-up.
                added += e["load"] - prev_load
            prev_load = e["load"]
            continue
        if (opened is not None and e["verb"] in LEVEL_VERBS and e["verb"] == opened["verb"]
                and abs(e["load"] - opened["load"]) < SAME_LEVEL_GAL):
            out.append(Interval(len(out) + 1, opened, e, added))
        opened, prev_load, added = e, e["load"], 0.0
    return out


def parse_time(text):
    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise ReportError("not an ISO 8601 time: %r" % text)
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t


def select(all_intervals, since=None, last=None):
    """The intervals the summary covers: closed at or after ``since``, then
    the last ``last`` of those."""
    chosen = all_intervals
    if since is not None:
        chosen = [i for i in chosen if "time" in i.closed and parse_time(i.closed["time"]) >= since]
    if last is not None:
        chosen = chosen[-last:] if last > 0 else []
    return chosen


def apply_pumped(all_intervals, pumped):
    """``pumped``: {interval number: gallons}."""
    by_number = {i.number: i for i in all_intervals}
    for number, gal in pumped.items():
        i = by_number.get(number)
        if i is None:
            raise ReportError("--pumped %d: there is no interval %d" % (number, number))
        if i.skip:
            raise ReportError("--pumped %d: interval %d is not usable (%s)" % (number, number, i.skip))
        i.pumped = gal


def combined_ratio(chosen):
    """(sum of fuel burned) / (sum of FUELUSED) over the intervals with a
    pumped figure, so a long interval counts for more than a short one.
    None when there is none."""
    have = [i for i in chosen if i.ratio is not None]
    if not have:
        return None, have
    burned = sum(i.pumped + i.added for i in have)
    used = sum(i.used for i in have)
    return burned / used, have


def _num(x, fmt):
    return "-" if x is None else fmt % x


def report(entries, bad, all_intervals, chosen, k_factor=None, source="the log"):
    rows = []
    rows.append("%s: %d loads, %d fill-to-the-same-level intervals"
                % (source, len(entries), len(all_intervals)))
    for n, why in bad:
        rows.append("  line %d skipped: %s" % (n, why))
    if not all_intervals:
        rows.append("")
        rows.append("No interval yet: fill to a known level and load it (FULL, TABS or SET), fly,")
        rows.append("then fill back to that level and load the same again.")
        return "\n".join(rows)
    rows.append("")
    rows.append("%3s  %-25s  %-10s %9s %7s %11s %8s %8s"
                % ("#", "closed (UTC)", "level", "FUELUSED", "added", "expect pump", "pumped", "ratio"))
    covered = set(i.number for i in chosen)
    for i in all_intervals:
        line = "%3d  %-25s  %-10s %9.3f %7.3f %11.3f %8s %8s" % (
            i.number, i.closed.get("time", "?"), i.level, i.used, i.added, i.expect_pump,
            _num(i.pumped, "%.2f"), _num(i.ratio, "%.4f"))
        if i.skip:
            line += "  not usable: " + i.skip
        elif i.number not in covered:
            line += "  (outside --since/--last)"
        rows.append(line)
    rows.append("")
    ratio, have = combined_ratio(chosen)
    if ratio is None:
        rows.append("No ratio yet: give the gallons pumped at a closing fill, as --pumped N=GAL.")
    else:
        rows.append("Ratio (pumped + added) / FUELUSED over %d interval%s (%s): %.4f"
                    % (len(have), "" if len(have) == 1 else "s",
                       ", ".join(str(i.number) for i in have), ratio))
        if ratio > 1.0:
            rows.append("  The flow reads low: the engine burned %.1f%% more than FUELUSED, "
                        "so FUELREM reads high." % ((ratio - 1.0) * 100.0))
        elif ratio < 1.0:
            rows.append("  The flow reads high: the engine burned %.1f%% less than FUELUSED."
                        % ((1.0 - ratio) * 100.0))
        if k_factor is not None:
            rows.append("  K-factor (pulses per unit of fuel): %g -> %.0f  (K / ratio)"
                        % (k_factor, k_factor / ratio))
    rows.append("")
    rows.append(GAP_NOTE)
    return "\n".join(rows)


def _pumped_arg(text):
    try:
        n, gal = text.split("=", 1)
        n, gal = int(n), float(gal)
    except ValueError:
        raise argparse.ArgumentTypeError("expected N=GAL, as 3=9.8: %r" % text)
    if n < 1 or not gal >= 0.0:
        raise argparse.ArgumentTypeError("N from 1, GAL at least 0: %r" % text)
    return n, gal


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m fixgw.tools.fuel_report",
        description="Fuel flow calibration report from the fuel plugin's fuel_log.jsonl.")
    ap.add_argument("log", help="the calibration log, by default {CONFIG}/fuel_log.jsonl")
    ap.add_argument("--pumped", action="append", type=_pumped_arg, default=[], metavar="N=GAL",
                    help="gallons the pump delivered at interval N's closing fill (repeatable)")
    ap.add_argument("--since", type=parse_time, metavar="TIME",
                    help="summarise only intervals closed at or after this ISO 8601 time "
                         "(UTC unless given), for example the last K-factor change")
    ap.add_argument("--last", type=int, metavar="N", help="summarise only the last N intervals")
    ap.add_argument("--k-factor", type=float, metavar="K",
                    help="the flow source's current K-factor, to print the corrected one")
    args = ap.parse_args(argv)
    try:
        with open(args.log) as f:
            entries, bad = read_log(f)
        found = intervals(entries)
        apply_pumped(found, dict(args.pumped))
        chosen = select(found, since=args.since, last=args.last)
    except (OSError, ReportError) as e:
        print("fuel_report: %s" % e, file=sys.stderr)
        return 2
    print(report(entries, bad, found, chosen, k_factor=args.k_factor, source=args.log))
    return 0


if __name__ == "__main__":
    sys.exit(main())
