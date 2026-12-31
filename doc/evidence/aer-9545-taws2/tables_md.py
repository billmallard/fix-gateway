#  SPDX-License-Identifier: GPL-2.0-or-later
"""``tso_tables.py --json`` output as the record's pass/fail table.

    python3 tables_md.py tables.json > tables.md
"""

import json
import sys

TITLE = {
    "A": "Table A, cruise descent (App. 3 para. 1.2): warning no lower than column E, "
         "no alert above column F, 200 ft kept after a 3 s delay and a 1.0 g pull",
    "B": "Table B, level cruise over a 5,000 ft cell (App. 3 para. 1.3), the +0/-50 ft tolerance flown at both ends",
    "E": "Table E, final approach descent (App. 3 para. 1.6): warning no lower than column E, "
         "no alert above column F, 100 ft kept after a 1 s delay and a 1.0 g pull",
    "F": "Table F, level at the MDA over a 400 ft cell 2 nm from the runway (App. 2 para. 1.7, "
         "applied as written by App. 3 para. 1.7)",
    "G": "Table G, imminent impact, 100-250 kt (App. 2 para. 2.0, 1.0 g by App. 3 para. 2.0): "
         "positive clearance of the cell after a 1 s delay and a pull to a 6 degree climb",
    "4.2": "Nuisance, App. 3 para. 4.2: 2,000 fpm levelled at 500 ft with a 10 % lead, no alert",
    "4.3": "Nuisance, App. 3 para. 4.3: 1,000 fpm on a final approach segment levelled at 250 ft, no alert",
}


def detail(t, r):
    if t in ("A", "E"):
        s = "warning at %s ft (margin %s), first alert at %s ft (margin %s), recovered to %s ft (margin %s)" % (
            r["warn_hat"], r["margin_e"], r["first_alert_hat"], r["margin_f"], r["recovered_ft"],
            r["margin_recovery"])
        if t == "E":
            s += ", %s nm from the threshold" % r["warn_rwy_nm"]
        return s
    if t in ("B", "F"):
        if r["first_alert_s_before_cell"] is None:
            return "no alert"
        s = "first alert %s s before the cell" % r["first_alert_s_before_cell"]
        if r["first_warning_s_before_cell"] is not None:
            s += ", warning %s s before" % r["first_warning_s_before_cell"]
        return s + " (%s)" % r["phase"]
    if t == "G":
        return "escape began %s s before the cell (%s); cleared it by %s ft" % (
            r["alert_s_before_cell"], r["phase"], r["cell_clearance_ft"])
    return ("no alert; least margin to the RTC %s ft" % r["margin"]) if r["ok"] else (
        "alert at %s ft" % r["first_alert_hat"])


def main():
    d = json.load(open(sys.argv[1]))
    rows = d["lines"]
    n = sum(1 for r in rows if r["ok"])
    print("%d of %d lines pass (Table G escape flown from the first %s)." % (
        n, len(rows), "warning" if d["g_reading"] == "warning" else "alert"))
    cur = None
    for r in rows:
        if r["table"] != cur:
            cur = r["table"]
            print("\n**%s**\n" % TITLE[cur])
            print("| Line | Result | Measured |")
            print("|---|---|---|")
        print("| %s | %s | %s |" % (r["line"], "pass" if r["ok"] else "**FAIL**", detail(cur, r)))
    if d.get("extras"):
        print("\n**Beside the tables** (not TSO lines): Table B with the vertical speed reading +/-200 fpm while "
              "the height holds, the edge of App. 3 para. 1.3's level flight; and turning flight (App. 1 "
              "para. 3.1.3 asks for it and gives no test): a 0.3 nm box 50 ft above the aircraft, 30 s ahead "
              "along a level turn or straight ahead of it\n")
        print("| Check | Result | Measured |")
        print("|---|---|---|")
        for r in d["extras"]:
            if r["table"] == "B+":
                m = detail("B", r)
            elif r["table"] == "R":
                if "helipad_read_as_runway" in r:
                    m = "helipad read as a runway: %s; %s" % (r["helipad_read_as_runway"], detail("B", r))
                else:
                    m = "warning %s s before the wall; dropped: %s" % (r["warning_s_before_wall"],
                                                                     r["dropped_s_before_wall"] or "never")
            else:
                m = ("alerted %s s after the box was placed, 30 s out" % r["first_alert_s"]) if r["alerted"] else "no alert"
                m += " (expected: %s)" % r["expected"]
            print("| %s | %s | %s |" % (r["line"], "pass" if r["ok"] else "**FAIL**", m))
    if d.get("bounds"):
        print("\n**Bounds** (each found by bisection with the other numbers held at the chosen values)\n")
        print("| Line | Number | Bound, s |")
        print("|---|---|---|")
        for b in d["bounds"]:
            print("| %s | %s | %s |" % (b["line"], b["what"], b["value"]))


if __name__ == "__main__":
    main()
