#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): the SITL harness's entry point, for the CI job and
#  by hand. tests/sitl/README.md has the commands. FGCCI2 (fix-gateway#629)
#  adds the guidance computer's sequence. THR0a (fix-gateway#654) adds the
#  known failures. ILMON2 (fix-gateway#821) adds the conformance suite.
#
"""Fly one sequence on one inner loop and say whether it passed.

usage: python -m tests.sitl.run [--sequence inner_loop|guidance|monitor|speed|conformance] [--inner-loop sitl|standin]
                                [--out DIR] [--cache DIR] [--instance N]
                                [--throttle PCT] [--timeout S] [--summary FILE]

Run from the repository root, with ``src`` on PYTHONPATH (or fixgw installed).
Writes ``<out>/summary.json`` (each check with its result and measured time)
and, on SITL, the logs ``sitl_bus.py`` lists. Exit status: 0 every check
passed, 1 a check failed, 2 VOID (the setup failed; nothing was tested),
3 the run timed out. ``--summary`` appends the checks as a markdown table
(the CI job's step summary).

A check listed in ``KNOWN_FAILURES`` for the sequence and inner loop flown is
reported ``known``, with its reason, and does not fail the run. If none of an
entry's checks failed, the run fails: the limit it documents is gone, so the
entry goes too.
"""
import argparse
import importlib
import json
import os
import sys
import threading
import time

SEQUENCES = ("inner_loop", "guidance", "monitor", "speed", "conformance")
KNOWN = "known"

# What an inner loop is known not to fly, kept in the gate so that it fails
# honestly and a later inner loop has to pass it (Bill, 2026-12-22, AER-8680).
# Each entry: the checks whose names start with ``segment`` and hold one of
# ``checks``, and why. The sequences name no inner loop; this file does.
KNOWN_FAILURES = {
    ("inner_loop", "sitl"): (
        dict(segment="descend 500 fpm after the 60 s hold",
             checks=("the airplane's VS past", "within 50 ft"),
             why="ArduPlane pitch-only: TECS's throttle integrator winds up while its "
                 "throttle drives nothing, and a clipped throttle demand freezes the "
                 "height demand (AP_TECS.cpp 1295-1302), so a descent after a level "
                 "hold never starts. No parameter cures it on the SR22 (THR0, AER-8617; "
                 "doc/flight_guidance.md 4.7)"),
    ),
    ("speed", "sitl"): (
        dict(segment="ALT at idle",
             checks=("IAS never more than", "IAS within", "no AP MISTRACK",
                     "the autopilot engaged throughout"),
             why="SITL's plane cannot hold its 35.3 kt minimum at idle within ArduPlane's "
                 "-20 deg pitch limit: nose on the limit it glides at 28 kt and 970 fpm, "
                 "and 36 kt takes about -37 deg. The cut dips it to 25-26 kt (0.2 g; a GA "
                 "airplane at an L/D of 10 slows at 0.1 g). Then one of two: the pitch "
                 "sits past the guidance computer's 20 deg envelope for 2 s, AP LIMIT "
                 "disconnects, and ArduPlane's own mode dives the speed back (most runs; "
                 "FGCSPD's recovery, AER-8762); or it stays inside, the autopilot holds 28 "
                 "kt, and ArduPlane's altitude target falls behind the VS ramp, an ALT "
                 "mistrack (2 of 45 CI runs, 2026-12-25 and 26, AER-9089)"),
    ),
}


def mark_known(results, entries, fail):
    """Mark each known failure ``known``, in place. An entry none of whose
    checks failed becomes a failed check of its own."""
    for e in entries:
        hit = 0
        for r in results:
            if (r["result"] == fail and r["name"].startswith(e["segment"])
                    and any(c in r["name"] for c in e["checks"])):
                r["result"], r["known"] = KNOWN, e["why"]
                hit += 1
        if not hit:
            results.append(dict(
                name="known failure: %s" % e["segment"], result=fail,
                why="none of its checks failed: the limit it documents is gone; "
                    "take it out of KNOWN_FAILURES in tests/sitl/run.py"))
    return results


def markdown(summary):
    head = "### %s: `%s` on %s, %.0f s" % (
        summary["verdict"].upper(), summary["sequence"], summary["inner_loop"], summary["wall_s"])
    lines = [head, "", "| Check | Result | Measured |", "|---|---|---|"]
    for r in summary["checks"]:
        got = ", ".join("%s %s" % (k, v) for k, v in r.items() if k not in ("name", "result", "t"))
        lines.append("| %s | %s | %s |" % (r["name"], r["result"], got.replace("|", "/")))
    return "\n".join(lines) + "\n\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sequence", choices=SEQUENCES, default="inner_loop")
    ap.add_argument("--inner-loop", choices=("sitl", "standin"), default="sitl")
    ap.add_argument("--out", default="sitl-out")
    ap.add_argument("--cache", default=os.environ.get("FIXGW_SITL_CACHE", "~/.cache/fixgw-sitl"))
    ap.add_argument("--instance", type=int, default=12,
                    help="SITL instance: TCP ports 5760+10N and 5762+10N")
    ap.add_argument("--throttle", type=float, default=50.0,
                    help="the pilot's lever, percent (inner_loop.parm says why 50)")
    ap.add_argument("--timeout", type=float, default=1200.0, help="seconds for the whole run")
    ap.add_argument("--summary", default=None, help="append a markdown table here")
    a = ap.parse_args(argv)
    out = os.path.join(os.path.abspath(a.out), a.inner_loop)
    if a.sequence != "inner_loop":
        out = os.path.join(os.path.abspath(a.out), a.sequence, a.inner_loop)
    os.makedirs(out, exist_ok=True)
    sequence = importlib.import_module("tests.sitl.%s_sequence" % a.sequence)
    # A sequence that flies the guidance computer has its plugin on the bus.
    guidance = getattr(sequence, "GUIDANCE", False)
    t_start = time.monotonic()
    bus = None

    def watchdog():
        time.sleep(a.timeout)
        print("TIMEOUT: the run passed %d s" % a.timeout, flush=True)
        if bus is not None:
            bus.close()
        os._exit(3)

    threading.Thread(target=watchdog, daemon=True).start()
    results, error = [], None
    try:
        if a.inner_loop == "sitl":
            from tests.sitl.sitl_bus import HarnessError, SitlBus
            try:
                bus = SitlBus(out, a.cache, instance=a.instance, throttle=a.throttle,
                              guidance=guidance,
                              takeoff_m=getattr(sequence, "TAKEOFF_M", 400))
            except HarnessError as e:
                error = str(e)
        else:
            import fixgw.database as fixdb
            from tests.sitl.standin_bus import StandInBus
            fixdb.init("src/fixgw/config/database.yaml")
            bus = StandInBus(guidance=guidance)
        if error is None:
            bus.say("sequence %s on %s" % (a.sequence, a.inner_loop))
            # A sequence that writes strips or a report is given the output directory.
            if getattr(sequence, "STRIPS", False):
                results = sequence.run(bus, out)
            else:
                results = sequence.run(bus)
            results = mark_known(results, KNOWN_FAILURES.get((a.sequence, a.inner_loop), ()),
                                 sequence.FAIL)
    finally:
        if bus is not None:
            bus.close()
    if error is not None:
        results = [dict(name="harness", result=sequence.VOID, why=error)]
        print("VOID harness: %s" % error, flush=True)
    verdict = sequence.verdict(results)
    summary = dict(sequence=a.sequence, inner_loop=a.inner_loop, verdict=verdict,
                   wall_s=round(time.monotonic() - t_start, 1), checks=results)
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    if bus is not None:
        with open(os.path.join(out, "sequence.log"), "w") as f:
            f.write("\n".join(bus.lines) + "\n")
    if a.summary:
        with open(a.summary, "a") as f:
            f.write(markdown(summary))
    bad = [r for r in results if r["result"] not in (sequence.PASS, sequence.NOTE)]
    notes = [r for r in results if r["result"] == sequence.NOTE]
    known = [r for r in results if r["result"] == KNOWN]
    print("%s: %s on %s, %d checks, %d not passed (%d of them known), %d notes, %.0f s" % (
        verdict.upper(), a.sequence, a.inner_loop, len(results) - len(notes), len(bad),
        len(known), len(notes), summary["wall_s"]), flush=True)
    for r in notes:
        print("  NOTE at %s s: %s" % (r["t"], {k: v for k, v in r.items()
                                               if k not in ("name", "result", "t")}))
    for r in bad:
        print("  %s %s %s" % (r["result"].upper(), r["name"],
                              {k: v for k, v in r.items() if k not in ("name", "result")}))
    return {sequence.PASS: 0, sequence.FAIL: 1}.get(verdict, 2)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    # The plugins' threads are daemons, but pymavlink's and the database's
    # are not all: leave without waiting on them.
    os._exit(code)
