# TFCNET2 (AER-8760) mutants: each plants one fault in the tfcnet plugin, its
# mapper or the shared traffic writer, runs the tests that should catch it,
# and puts the file back.  Run from the repository root:
#   python3 doc/evidence/aer-8760-tfcnet2/mutants.py [name ...]
# Every line should read KILLED.
import subprocess, shutil, os, sys
ENV = dict(os.environ, QT_QPA_PLATFORM="offscreen",
           PYTHONPATH="src" + os.pathsep + os.environ.get("PYTHONPATH", ""))
R = "src/fixgw/plugins/tfcnet/readsb.py"; P = "src/fixgw/plugins/tfcnet/__init__.py"; W = "src/fixgw/plugins/stratux/traffic.py"
MUT = [
 ("dir as track", R, 'track = _number(a.get("track"))', 'track = _number(a.get("track", a.get("dir")))', "tests/plugins/tfcnet/test_readsb.py"),
 ("tilde ignored", R, "    if non_icao and atype in (0, 2):\n        atype = atype + 1\n", "", "tests/plugins/tfcnet/test_readsb.py"),
 ("alt_geom substituted", R, 'alt = _within(alt_baro, -1000.0, 101350.0)', 'alt = _within(alt_baro if alt_baro is not None else a.get("alt_geom"), -1000.0, 101350.0)', "tests/plugins/tfcnet/test_readsb.py"),
 ("poll in the writer loop", P, "        if self.writer is not None:\n            self.step()", "        if self.writer is not None:\n            if self.monotonic() >= getattr(self, '_due', 0):\n                self._due = self.monotonic() + self.poll_once()\n            self.step()", "tests/plugins/tfcnet/test_tfcnet.py::test_liveness_on_a_slow_server"),
 ("gdl90 liveness", P, "            heartbeat_timeout=3 * self.period_s + 1.0,", "", "tests/plugins/tfcnet/test_tfcnet.py::test_three_missed_polls_and_a_second_fail_the_source"),
 ("no dr_max", P, "            if now - t.pos_time > self.dr_max_s:", "            if False:", "tests/plugins/tfcnet/test_tfcnet.py -k dead_reckoning or dr_max or snapshot"),
 ("no claim", P, '        held = traffic.claim("tfcnet", self)', "        held = None", "tests/plugins/tfcnet/test_tfcnet.py -k refuses"),
 ("not shared", W, "SHARED_WRITER = True", "SHARED_WRITER = False", "tests/plugins/tfcnet/test_tfcnet.py::test_a_recorded_poll_fills_the_block"),
 ("no DR projection", R, "        if self.ttype == 1 and self.gs is not None and age > 0.0:", "        if False:", "tests/plugins/tfcnet"),
]
ONLY = sys.argv[1:]
for name, f, old, new, tests in MUT:
    if ONLY and name not in ONLY: continue
    if tests is None: continue
    src = open(f).read(); assert old in src, name
    if name == "poll in the writer loop":
        src = src.replace("        self.poller.start()", "        pass")
    shutil.copy(f, f + ".orig")
    try:
        open(f, "w").write(src.replace(old, new))
        args = tests.split(" -k ")
        cmd = [sys.executable, "-m", "pytest", "-q", "-o", "addopts=", "-x", args[0]] + (["-k", args[1]] if len(args) > 1 else [])
        r = subprocess.run(cmd, env=ENV, capture_output=True, text=True, timeout=300)
        last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:]
        print("%-24s %s" % (name, "KILLED" if r.returncode else "SURVIVED"), "|", last)
    finally:
        shutil.move(f + ".orig", f)
