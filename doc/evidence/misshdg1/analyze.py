#!/usr/bin/env python3
"""MISSHDG1 (AER-9630), GOMISS3's (AER-9472): one flight's timeline from its
run directory. On KHKY 24 the legs table shows the heading leg (FPLPHASE
HEADING) between the climb and the course to BZM, and the lateral mode on it.

    python analyze.py RUN_DIR [RUN_DIR ...]

For each run: the pilot's actions with their time from the decision, the
engine's leg changes and the autopilot's modes, the climb (lowest IAS, height
at each event) and how long until NAV flew the missed and until the hold.
Writes RUN_DIR/timeline.md and RUN_DIR/timeline.png. Reads actions.jsonl,
legs.jsonl, fix.jsonl(.gz) and truth.jsonl(.gz) as gomiss1_flight.py writes
them. GOMISS3 adds a summary of the MAP's suspend: the lateral modes and
messages from the suspend to Fly the missed, the heading held, and where the
turn began after the press.
"""
import gzip
import json
import math
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def rows(d, name):
    for fn, op in ((name, open), (name + ".gz", gzip.open)):
        p = os.path.join(d, fn)
        if os.path.exists(p):
            with op(p, "rt") as f:
                return [json.loads(x) for x in f if x.strip()]
    return []


def num(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def analyze(d):
    acts = rows(d, "actions.jsonl")
    legs = rows(d, "legs.jsonl")
    bus = rows(d, "fix.jsonl")
    truth = rows(d, "truth.jsonl")
    dec = next((a for a in acts if a["action"] == "decision"), None)
    if dec is None:
        return "no decision in %s" % d
    t0 = dec["t"]
    pilot = [a for a in acts if a["action"] != "decision" and not a["action"].startswith(
        ("NAV has not", "in the hold", "busy", "the MAP's suspend", "Fly the missed: not offered"))]
    out = ["# %s: timeline from the decision" % os.path.basename(os.path.abspath(d)), "",
           "Decision: %s, at %d ft." % (dec.get("why"), dec.get("alt", 0)), "",
           "| t (s) | Event | Alt (ft) | Lateral | Vertical | Plan | Message |", "|---|---|---|---|---|---|---|"]

    def lat_text(s):
        a, arm = s.get("APLAT") or "", s.get("APLATARM") or ""
        return a + (" (%s armed)" % arm if arm else "")

    def vert_text(s):
        a, arm = s.get("APVERT") or "", s.get("APVERTARM") or ""
        return a + (" (%s armed)" % arm if arm else "")

    events = []
    for a in acts:
        s = a.get("state", {})
        kind = "pilot" if a in pilot else "note"
        events.append((a["t"] - t0, ("**%s**" % a["action"]) if kind == "pilot" else a["action"],
                       a.get("alt", ""), lat_text(s), vert_text(s),
                       "leg %s, state %s" % (s.get("FPLACTLEG"), s.get("FPLSTATE")), s.get("APMSG") or ""))
    for g in legs:
        events.append((g["t"] - t0, "engine: leg %s %s %s" % (g["leg"], g["wp"] or "(no fix)", g["phase"]),
                       g.get("alt", ""), g["lat"] + (" (%s armed)" % g["latarm"] if g["latarm"] else ""),
                       g["vert"], "state %s; %s" % (g["state"], g.get("fplmsg") or ""), g.get("msg") or ""))
    # mode changes on the bus after the decision
    last = None
    for b in bus:
        if b["t"] < t0 - 1:
            continue
        key = (b.get("APLAT"), b.get("APLATARM"), b.get("APVERT"), b.get("APMSG"))
        if key != last and last is not None:
            events.append((b["t"] - t0, "modes", round(num(b.get("ALT"), 0)),
                           (b.get("APLAT") or "") + (" (%s armed)" % b["APLATARM"] if b.get("APLATARM") else ""),
                           b.get("APVERT") or "", "leg %s" % b.get("FPLACTLEG"), b.get("APMSG") or ""))
        last = key
    events.sort(key=lambda e: e[0])
    seen = set()
    for e in events:
        if e[0] > 900:
            break
        k = (round(e[0], 1), e[1])
        if k in seen:
            continue
        seen.add(k)
        out.append("| %.1f | %s | %s | %s | %s | %s | %s |" % e)

    after = [r for r in truth if r["t"] >= t0]
    ias_min = min((r["ias"] for r in after[: 20 * 120]), default=None)
    nav_take = next((b["t"] - t0 for b in bus if b["t"] > t0 + 1 and b.get("APLAT") == "GPS"
                     and num(b.get("FPLACTLEG"), 0) > 3), None)
    hold = next((g["t"] - t0 for g in legs if g["phase"] == "HOLD"), None)
    out += ["", "- Pilot actions after the decision: %d, the last at %.1f s." % (
        len(pilot), (pilot[-1]["t"] - t0) if pilot else 0),
        "- Lowest IAS in the first 120 s: %s kt." % (round(ias_min) if ias_min else "n/a"),
        "- NAV flying a missed leg from: %s." % ("%.1f s" % nav_take if nav_take is not None else "never"),
        "- The engine in its hold phase (FPLPHASE HOLD) from: %s." % ("%.0f s" % hold if hold is not None else "never")]
    out += suspend_summary(acts, bus, truth)
    out += heading_summary(acts, bus)
    with open(os.path.join(d, "timeline.md"), "w") as f:
        f.write("\n".join(out) + "\n")

    # the picture: height, IAS and track from the decision, the actions marked
    tt = [(r["t"] - t0) for r in after if r["t"] - t0 <= 300]
    fig, ax = plt.subplots(3, 1, figsize=(10, 7.5), sharex=True)
    ax[0].plot(tt, [r["alt"] for r in after[: len(tt)]], color="#1f6fb2")
    ax[0].set_ylabel("altitude, ft")
    ax[1].plot(tt, [r["ias"] for r in after[: len(tt)]], color="#2a8a3a")
    ax[1].set_ylabel("IAS, kt")
    ax[2].plot(tt, [r["hdg_mag"] for r in after[: len(tt)]], color="#8a3a8a")
    ax[2].set_ylabel("heading, deg M")
    ax[2].set_xlabel("seconds from the decision")
    for a in pilot:
        x = a["t"] - t0
        if x > 300:
            continue
        for axis in ax:
            axis.axvline(x, color="#999999", lw=0.8, ls="--")
        ax[0].annotate(a["action"].split(" (")[0], (x, ax[0].get_ylim()[1]), rotation=90, fontsize=7,
                       va="top", ha="right", color="#444444")
    for g in legs:
        x = g["t"] - t0
        if 0 <= x <= 300:
            ax[2].annotate("leg %s %s" % (g["leg"], g["wp"] or ("heading" if g.get("phase") == "HEADING" else "no fix")), (x, ax[2].get_ylim()[0]), rotation=90,
                           fontsize=7, va="bottom", ha="left", color="#8a3a8a")
    fig.suptitle("%s: the first 300 s after the decision" % os.path.basename(os.path.abspath(d)))
    fig.tight_layout()
    fig.savefig(os.path.join(d, "timeline.png"), dpi=90)
    return "\n".join(out)


def nm(a, b):
    """Great-circle distance between two bus rows' LAT/LONG, nm."""
    la1, lo1, la2, lo2 = (math.radians(num(x)) for x in (a.get("LAT"), a.get("LONG"), b.get("LAT"), b.get("LONG")))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(h))


def suspend_summary(acts, bus, truth):
    """GOMISS3: NAV through the MAP's suspend, and the turn after Fly the missed."""
    fly = next((a for a in acts if a["action"] == "Fly the missed"), None)
    # The flight's own suspend: the last change of FPLSUSPMAP to 1 before
    # Fly the missed (the bench's plan from before the flight may read 1 at
    # the start of the bus record).
    t_map, prev = None, None
    for b in bus:
        if fly is not None and b["t"] > fly["t"]:
            break
        cur = num(b.get("FPLSUSPMAP"), 0) == 1
        if cur and prev is False:
            t_map = b["t"]
        prev = cur
    if t_map is None or fly is None:
        return ["", "- GOMISS3: no MAP suspend or no Fly the missed in this run."]
    t_fly = fly["t"]
    window = [b for b in bus if t_map <= b["t"] <= t_fly]
    lats = sorted({str(b.get("APLAT")) for b in window})
    msgs = sorted({b.get("APMSG") for b in window if b.get("APMSG")})
    hdgs = [r["hdg_mag"] for r in truth if t_map <= r["t"] <= t_fly]
    spread = (max(hdgs) - min(hdgs)) if hdgs else None
    after = [r for r in truth if r["t"] >= t_fly]
    turn = next((r for r in after if abs(r.get("roll", 0)) > 5.0 and r["t"] - t_fly <= 120.0), None)
    lines = ["", "## GOMISS3: the MAP's suspend", "",
             "- Suspended at the MAP (FPLSUSPMAP 1) %.1f s before Fly the missed." % (t_fly - t_map),
             "- Lateral modes on the bus from the suspend to Fly the missed: %s." % ", ".join(lats),
             "- APMSG in that window: %s." % ("; ".join(msgs) if msgs else "none"),
             "- Heading in that window: %s." % ("%.0f-%.0f M (a spread of %.1f deg)" % (
                 min(hdgs), max(hdgs), spread) if hdgs else "n/a")]
    if turn is None:
        hd = [r["hdg_mag"] for r in after if r["t"] - t_fly <= 120.0]
        lines.append("- No bank past 5 deg after Fly the missed; heading over the next 120 s: %s." % (
            "%.0f-%.0f M" % (min(hd), max(hd)) if hd else "n/a"))
    else:
        # The MAP: where the airplane was on the suspend's first cycle (within
        # one engine cycle of it).
        at_map = next(b for b in bus if b["t"] >= t_map)
        near = min((b for b in bus if b["t"] >= t_fly), key=lambda b: abs(b["t"] - turn["t"]), default={})
        past = nm(at_map, near) if near else None
        lines.append("- The turn began (bank past 5 deg, %s) %.1f s after Fly the missed, %s nm past the MAP, at %d ft." % (
            "right" if turn["roll"] > 0 else "left", turn["t"] - t_fly,
            "%.2f" % past if past is not None else "n/a", round(turn["alt"])))
    nav_after = sorted({str(b.get("APLAT")) for b in bus if t_fly <= b["t"] <= t_fly + 120})
    lines.append("- Lateral modes in the 120 s after Fly the missed: %s." % ", ".join(nav_after))
    return lines


def _mean(degs):
    sn = sum(math.sin(math.radians(x)) for x in degs)
    cs = sum(math.cos(math.radians(x)) for x in degs)
    return math.degrees(math.atan2(sn, cs)) % 360.0


def _diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def heading_summary(acts, bus):
    """MISSHDG1: the heading leg, from the bus at 5 Hz. The lateral mode
    and messages on it, how long it lasted, and Safety and Compliance's
    measures of the track the engine judged from (AER-9651): the time from
    the start of the leg to the first 3 s with the track within 2 deg (the
    steady rule) and to the first 10 s whose halves' means agree within 5
    deg (the settled rule), and the largest 3 s track spread once settled."""
    fly = next((a for a in acts if a["action"] == "Fly the missed"), None)
    on = [b for b in bus if b.get("FPLPHASE") == "HEADING" and (fly is None or b["t"] >= fly["t"])]
    if not on:
        return ["", "## MISSHDG1: the heading leg", "", "- No FPLPHASE HEADING after Fly the missed."]
    t_on, t_off = on[0]["t"], on[-1]["t"]
    win = [b for b in bus if t_on <= b["t"] <= t_off and num(b.get("TRACK")) is not None]
    trk = [(b["t"], num(b.get("TRACK"))) for b in win]

    def first(rule):
        for i, (t, _k) in enumerate(trk):
            if rule(t):
                return t - t_on
        return None

    def steady(t):
        w = [k for tt, k in trk if t - 3.0 <= tt <= t]
        return t - t_on >= 3.0 and max(abs(_diff(k, w[-1])) for k in w) <= 2.0

    def settled(t):
        a = [k for tt, k in trk if t - 10.0 < tt <= t - 5.0]
        b = [k for tt, k in trk if t - 5.0 < tt <= t]
        return t - t_on >= 10.0 and a and b and abs(_diff(_mean(b), _mean(a))) <= 5.0

    t_st, t_se = first(steady), first(settled)
    spread = None
    if t_se is not None:
        rest = [(t, k) for t, k in trk if t >= t_on + t_se]
        spread = max((max(abs(_diff(k, k0)) for tt, k in rest if t0 - 3.0 <= tt <= t0)
                      for t0, k0 in rest), default=None)
    lats = sorted({str(b.get("APLAT")) for b in bus if t_on <= b["t"] <= t_off})
    msgs = sorted({b.get("APMSG") for b in bus if t_on <= b["t"] <= t_off and b.get("APMSG")})
    fplmsgs = sorted({b.get("FPLMSG") for b in bus if t_on <= b["t"] <= t_off + 5 and b.get("FPLMSG")})
    after = next((b for b in bus if b["t"] > t_off), {})
    return ["", "## MISSHDG1: the heading leg", "",
            "- FPLPHASE HEADING for %.0f s, %.0f s after Fly the missed." % (
                t_off - t_on, (t_on - fly["t"]) if fly else float("nan")),
            "- Lateral modes on it: %s; APMSG: %s; FPLMSG: %s." % (
                ", ".join(lats), "; ".join(msgs) or "none", "; ".join(fplmsgs) or "none"),
            "- After it: leg %s, FPLPHASE %s, APLAT %s." % (after.get("FPLACTLEG"), after.get("FPLPHASE"),
                                                             after.get("APLAT")),
            "- First steady track (2 deg for 3 s): %s; first settled (10 s halves within 5 deg): %s." % (
                "%.0f s" % t_st if t_st is not None else "never", "%.0f s" % t_se if t_se is not None else "never"),
            "- Largest 3 s track spread once settled: %s." % ("%.1f deg" % spread if spread is not None else "n/a"),
            "- Legs activated by hand: %d." % sum(1 for a in acts if str(a.get("action", "")).startswith("ACT"))]


if __name__ == "__main__":
    for d in sys.argv[1:]:
        print(analyze(d))
