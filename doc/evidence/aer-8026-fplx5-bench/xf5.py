#!/usr/bin/env python3
"""xf5.py -- FPLX5 (AER-8026, fix-gateway#280) bench probe: on a plan X-Plane
already holds, with NO plan load, do the in-sim plugin's set_dest and
direct_to put X-Plane's G1000 on the leg asked for?

FPLX5a (AER-7875) found that after an in-flight load no call sequence kept the
G1000 on its leg toward GVO (17 of 17 flew the GVO -> GOLET course instead).
FPLX5's GPSSRC = 0 follower makes the same calls on a plan X-Plane holds, with
no load.  This measures that case, on the same route and the same leg.

Runs ON the Beelink, detached, beside xf5a.py (whose plumbing it imports), in
one sim-bench session.  It is the plugin's only client; nothing on the bench is
restarted.  Per case, while X-Plane is established toward entry j (no push):

  same      set_dest j       re-select the leg it is on: want j, leg j
  skip      set_dest j+1     Activate Leg forward:       want j+1, leg j+1
  back      set_dest j       Activate Leg back:          want j, leg j
  dto_next  direct_to j+1    Direct-To forward:          want j+1, the dto course
  dto_back  direct_to j      Direct-To back:             want j, the dto course
  back2     set_dest j       Activate Leg back from a direct-to: want j, leg j

then skip/back again while there is room.  Each step is judged 7 to 15 s after
its call: X-Plane's entry is the one wanted and its desired course is within
TOL of the wanted course.  The evidence is judged again from the truth log.

Natural sequencing is logged too (live.jsonl at 5 Hz: the plugin's entry and
X-Plane's desired course), for when the reported entry flips against the course.

    python3 xf5.py --dir . [--xp 10.110.10.167] [--cases 1,2]
"""
import argparse
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xf5a  # noqa: E402
from xf5a import adiff, brg_true  # noqa: E402

TOL = 2.0
JUDGE_FROM_S, JUDGE_TO_S = 7.0, 15.0
GAP_S = 2.0
MIN_NM = 2.5        # no step this close to the TO fix (turn anticipation)


class Probe(xf5a.Probe):
    def step(self, j, name, op, idx):
        """One call, judged. ``want`` is (entry, course or None for dto)."""
        row = {"case_j": j, "fix": self.pts[j][0], "step": name, "op": op, "index": idx,
               "pre": {"dest": self.dest, "crs": self.v.get("crs"), "nm_to": round(self.nm_to(j), 2),
                       "lat": self.v.get("lat"), "lon": self.v.get("lon"), "trk": self.v.get("trk")}}
        want_leg = round(self.leg_mag(idx), 2)
        dto = round(self.to_mag(brg_true(self.pos(), self.pts[idx][1:])), 2) if op == "direct_to" else None
        row.update(want_dest=idx, want_leg=want_leg, dto_mag=dto)
        try:
            t = self.send({"op": op, "plan": "primary", "index": idx})
        except (RuntimeError, OSError) as e:
            row["verdict"] = "LINK " + str(e)
            return row
        row["t_call"] = round(t, 3)
        samples = []
        while time.time() < t + JUDGE_TO_S and not self.stopped():
            samples.append((time.time() - t, self.dest, self.v.get("crs"), self.ident(), self.v.get("xtk")))
            time.sleep(0.2)
        tail = [s for s in samples if s[0] >= JUDGE_FROM_S and s[2] is not None]
        row["tail_dest"] = sorted(set(s[1] for s in tail if s[1] is not None))
        row["tail_ident"] = sorted(set(s[3] for s in tail))
        crs = statistics.median(s[2] for s in tail) if tail else None
        row["tail_crs"] = round(crs, 2) if crs is not None else None
        row["tail_xtk"] = round(statistics.median(s[4] for s in tail if s[4] is not None), 3) if tail else None
        on_leg = crs is not None and adiff(crs, want_leg) <= TOL
        on_dto = crs is not None and dto is not None and adiff(crs, dto) <= TOL
        ok = bool(tail) and row["tail_dest"] == [idx] and (on_dto if op == "direct_to" else on_leg)
        row["verdict"] = "PASS" if ok else "FAIL"
        row["how"] = "leg" if on_leg else ("dto" if on_dto else None)
        return row

    def run_case(self, j, c0):
        plan = [("same", "set_dest", j), ("skip", "set_dest", j + 1), ("back", "set_dest", j),
                ("dto_next", "direct_to", j + 1), ("dto_back", "direct_to", j), ("back2", "set_dest", j)]
        plan += [("skip#2", "set_dest", j + 1), ("back#2", "set_dest", j)] * 3
        for name, op, idx in plan:
            if self.stopped():
                return
            if self.nm_to(j) < MIN_NM:
                self.log("case", j, "too close to", self.pts[j][0], "at", name)
                break
            row = self.step(j, name, op, idx)
            row["c0"] = round(c0, 2)
            row["t_end"] = round(time.time(), 3)
            self.rec("trials", row)
            self.log("STEP", j, self.pts[j][0], name, op, idx, row.get("verdict"), "crs", row.get("tail_crs"),
                     "leg", row.get("want_leg"), "dto", row.get("dto_mag"), "dest", row.get("tail_dest"),
                     "ident", row.get("tail_ident"))
            time.sleep(GAP_S)
        # leave X-Plane on the case's leg, as it was
        if self.dest != j and not self.stopped():
            row = self.step(j, "restore", "set_dest", j)
            row["restore"] = True
            self.rec("trials", row)
            self.log("RESTORE", j, row.get("verdict"), "crs", row.get("tail_crs"))

    def run(self):
        for fn in (self.plugin_loop, self.rref_loop, self.live_loop):
            threading.Thread(target=fn, daemon=True).start()
        self.log("start", "xp", self.a.xp, "plugin", self.a.port, "rref", self.a.rref_port,
                 "cases", sorted(self.a.cases))
        done, last_dest, t_dest, stable, since = set(), None, time.time(), [], None
        while not self.stopped():
            time.sleep(0.2)
            if not self.coupled() or self.sock is None or self.dest is None:
                since = None
                continue
            since = since or time.time()
            if time.time() - since < self.a.couple_s:
                continue
            if self.dest != last_dest:
                last_dest, t_dest, stable = self.dest, time.time(), []
                self.log("X-Plane entry", self.dest, self.ident(), "crs", round(self.v.get("crs", -1), 1))
            j = self.dest
            if j not in self.a.cases or j in done:
                continue
            stable = (stable + [self.v.get("crs")])[-25:]
            if len(stable) < 25 or max(adiff(c, stable[-1]) for c in stable) > 0.5 or self.nm_to(j) < MIN_NM:
                continue
            c0 = statistics.median(stable)
            self.learn_var(j, c0)
            if adiff(c0, self.leg_mag(j)) > xf5a.C0_TOL:
                if time.time() - t_dest > 60:
                    self.log("entry", j, "course", round(c0, 1), "is not the leg's", round(self.leg_mag(j), 1),
                             "-- case skipped")
                    done.add(j)
                continue
            self.log("CASE entry", j, self.pts[j][0], "C0", round(c0, 2), "leg_mag", round(self.leg_mag(j), 2),
                     "nm", round(self.nm_to(j), 1))
            self.run_case(j, c0)
            done.add(j)
        self.log("stop")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--xp", default="10.110.10.167")
    ap.add_argument("--xp-port", type=int, default=49000)
    ap.add_argument("--port", type=int, default=49820)
    ap.add_argument("--rref-port", type=int, default=49075)
    ap.add_argument("--couple-s", type=float, default=10.0)
    ap.add_argument("--cases", default="1,2", help="entries to run the steps on")
    ap.add_argument("--deadline", type=float, default=0, help="epoch s; stop then")
    a = ap.parse_args()
    a.cases = {int(x) for x in a.cases.split(",") if x}
    a.repro = set()
    p = Probe(a)
    if a.deadline:
        timer = threading.Timer(max(0, a.deadline - time.time()), p.stop.set)
        timer.daemon = True     # never outlives run(): the STOP marker ends it
        timer.start()
    p.run()


if __name__ == "__main__":
    main()
