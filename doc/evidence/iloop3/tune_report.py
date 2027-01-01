#!/usr/bin/env python3
"""ILOOP3: a tune record (``python -m fixgw.ilbox --tune``) as a table, and
its trace as a strip chart.

    python tune_report.py RUN/tune.json.gz > RUN/tune.md
    python tune_report.py RUN/tune.json.gz --png RUN/tune.png

The table: the phases and their times, each input (its amplitude, the peak
rate it drew, whether it was fitted), each fit's coefficients and r-squared,
the gains set, and the report on the loops (the pitch step, the gain
margins, the clamp on ``s``, the closed loops at Vy). The chart: pitch, bank,
the surfaces and IAS against time, the phases shaded.
"""
import argparse
import gzip
import json

FITS = (("pitch_v_ref", ("m_alpha", "m_q", "m_de", "z_alpha", "vsi_lag_s", "delay_s",
                         "r2_q", "r2_theta", "r2_vs", "ias_kt")),
        ("pitch_vy", ("m_alpha", "m_q", "m_de", "z_alpha", "vsi_lag_s", "delay_s",
                      "r2_q", "r2_theta", "r2_vs", "ias_kt")),
        ("roll_v_ref", ("l_p", "l_da", "delay_s", "r2_p", "r2_phi", "ias_kt")),
        ("roll_vy", ("l_p", "l_da", "delay_s", "r2_p", "r2_phi", "ias_kt")))
GAINS = ("k_t", "k_q", "k_ti", "k_turn", "k_phi", "k_p", "k_pi", "v_ref_kias", "s_min", "s_max")


def g(x, f="%.4g"):
    return "-" if x is None else (f % x if isinstance(x, (int, float)) else str(x))


def table(r):
    out = ["**%s**%s in %s s of the simulator's clock." % (
        r["status"], (": " + r["why"]) if r.get("why") else "", g(r.get("seconds"), "%.1f"))]
    if r.get("hand_over"):
        out.append("Hand-over: %s." % r["hand_over"])
    if r.get("fit_seconds"):
        out.append("The fits took %s s each, aside, while the airplane flew on." % ", ".join(
            "%.1f" % s for s in r["fit_seconds"]))
    out += ["", "| Phase | from, s |", "|---|---|"]
    out += ["| %s | %.1f |" % (name, t) for name, t in r["phases"]]
    for axis in ("pitch_inputs", "roll_inputs"):
        out += ["", "| %s: amplitude, travel | peak rate, deg/s | fitted |" % axis.split("_")[0],
                "|---|---|---|"]
        out += ["| %.3f | %.1f | %s |" % (i["amp"], i["peak"], "yes" if i["fitted"] else "no, too small")
                for i in r[axis]]
    for name, keys in FITS:
        f = r.get("fits", {}).get(name)
        if not f:
            continue
        out += ["", "| %s | %s |" % (name, " | ".join(keys)), "|---|" + "---|" * len(keys),
                "| | %s |" % " | ".join(g(f.get(k)) for k in keys)]
    if r.get("params"):
        out += ["", "| " + " | ".join(GAINS) + " |", "|" + "---|" * len(GAINS),
                "| " + " | ".join(g(r["params"].get(k)) for k in GAINS) + " |"]
    rep = r.get("report") or {}
    if rep:
        st = rep.get("pitch_step", {})
        out += ["", "- The pitch step on the fit: in to 5%% in %s s, 90%% in %s s, %s%% over; share %s%s." % (
            g(st.get("settle_s"), "%.2f"), g(st.get("rise90_s"), "%.2f"),
            g(100 * st.get("overshoot", 0), "%.1f"), g(st.get("share"), "%.3f"),
            "; **target not met**" if st.get("target_met") is False else ""),
            "- The loop's delay %s s; gain margin %s at V_ref and %s at Vno." % (
            g(rep.get("loop_delay_s"), "%.3f"), g(rep.get("gain_margin_v_ref"), "%.2f"),
            g(rep.get("gain_margin_fast"), "%.2f")),
            "- More delay the loop takes at Vno before it goes unstable: %s s on the schedule, "
            "%s s at the clamp's end." % (g(rep.get("delay_margin_fast_s"), "%.3f"),
                                          g(rep.get("delay_margin_fast_at_s_max_s"), "%.3f")),
            "- The clamp on s: %s from the margin, %s needed at the lowest speed%s." % (
            g(rep.get("s_max_from_margin"), "%.2f"), g(rep.get("s_needed_at_v_low"), "%.2f"),
            ": **short**" if rep.get("clamp_short") else "")]
        for k in ("pitch_at_v_ref", "pitch_at_v2", "roll_at_v_ref", "roll_at_v2"):
            p = rep.get(k)
            if p:
                extra = ", ".join("%s %s" % (a, g(b, "%.2f")) for a, b in p.items()
                                  if a not in ("zeta", "wn", "roots"))
                out.append("- %s: the fastest pair at damping %s, %s rad/s%s." % (
                    k, g(p["zeta"], "%.2f"), g(p["wn"], "%.1f"), ("; " + extra) if extra else ""))
    return "\n".join(out)


def strips(r, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    f = r["trace_fields"]
    cols = {k: [row[i] for row in r["trace"]] for i, k in enumerate(f)}
    t = cols["t"]
    fig, ax = plt.subplots(4, 1, figsize=(11, 9), sharex=True)
    for a, keys, label in ((ax[0], ("pitch",), "pitch, deg"), (ax[1], ("roll",), "bank, deg"),
                           (ax[2], ("de", "da"), "surfaces, travel"), (ax[3], ("ias",), "IAS, kt")):
        for k in keys:
            a.plot(t, cols[k], lw=0.8, label=k)
        a.set_ylabel(label)
        a.grid(alpha=0.3)
        if len(keys) > 1:
            a.legend(loc="upper right", fontsize=8)
    edges = [p[1] for p in r["phases"]] + [t[-1]]
    for i, (name, t0) in enumerate(r["phases"][:-1]):
        for a in ax:
            a.axvspan(t0, edges[i + 1], color="C%d" % (i % 10), alpha=0.06)
        ax[0].text(t0, ax[0].get_ylim()[1], name, fontsize=7, rotation=60, va="bottom")
    ax[-1].set_xlabel("s, the simulator's clock")
    fig.tight_layout()
    fig.savefig(path, dpi=100)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("record")
    ap.add_argument("--png")
    a = ap.parse_args()
    r = json.load((gzip.open if a.record.endswith(".gz") else open)(a.record, "rt"))
    if a.png:
        strips(r, a.png)
    else:
        print(table(r))


if __name__ == "__main__":
    main()
