#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  FGCCI (fix-gateway#620): the SITL harness's entry point, for the CI job and
#  by hand. tests/sitl/README.md has the commands. FGCCI2 (fix-gateway#629)
#  adds the guidance computer's sequence.
#
"""Fly one sequence on one inner loop and say whether it passed.

usage: python -m tests.sitl.run [--sequence inner_loop|guidance|monitor] [--inner-loop sitl|standin]
                                [--out DIR] [--cache DIR] [--instance N]
                                [--throttle PCT] [--timeout S] [--summary FILE]

Run from the repository root, with ``src`` on PYTHONPATH (or fixgw installed).
Writes ``<out>/summary.json`` (each check with its result and measured time)
and, on SITL, the logs ``sitl_bus.py`` lists. Exit status: 0 every check
passed, 1 a check failed, 2 VOID (the setup failed; nothing was tested),
3 the run timed out. ``--summary`` appends the checks as a markdown table
(the CI job's step summary).
"""
import argparse
import importlib
import json
import os
import sys
import threading
import time

SEQUENCES = ("inner_loop", "guidance", "monitor")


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
                              guidance=guidance)
            except HarnessError as e:
                error = str(e)
        else:
            import fixgw.database as fixdb
            from tests.sitl.standin_bus import StandInBus
            fixdb.init("src/fixgw/config/database.yaml")
            bus = StandInBus(guidance=guidance)
        if error is None:
            bus.say("sequence %s on %s" % (a.sequence, a.inner_loop))
            results = sequence.run(bus)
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
    print("%s: %s on %s, %d checks, %d not passed, %d notes, %.0f s" % (
        verdict.upper(), a.sequence, a.inner_loop, len(results) - len(notes), len(bad),
        len(notes), summary["wall_s"]), flush=True)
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
