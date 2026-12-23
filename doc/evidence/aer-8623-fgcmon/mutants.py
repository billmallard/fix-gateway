import subprocess, os, sys
A=os.environ.get("AGENT_HOME", ".")
env=dict(os.environ, LD_LIBRARY_PATH=A+"/qtlibs/root/usr/lib/x86_64-linux-gnu", QT_QPA_PLATFORM="offscreen", PYTHONPATH="src:"+A+"/tess1-deps")
C="src/fixgw/plugins/guidance/computer.py"; M="src/fixgw/plugins/guidance/monitor.py"
mutants = {
 "no envelope monitor": (C, '''        if self.envelope is None:
            self.envelope = Envelope(''', '''        return False
        if self.envelope is None:
            self.envelope = Envelope('''),
 "no trend test (limit always)": (M, "        self.recovering = self.outside(roll, pitch)", "        self.recovering = False"),
 "no divergence test": (M, "            if self.away.held(away, now) >= AWAY_S:", "            if False:"),
 "no recovery time bound": (M, "            if now - self.at >= RECOVER_S:", "            if False:"),
 "no attitude miscompare": (M, "        if abs(wrap180(il_roll - roll)) > MISCOMPARE_DEG:", "        if False:"),
 "no pitch miscompare": (M, "        elif abs(il_pitch - pitch) > MISCOMPARE_DEG:", "        elif False:"),
 "no datum miscompare": (M, "        elif datum > DATUM_FT:", "        elif False:"),
 "no mistrack verdict": (C, "            self.monitor_lost or self.active[\"lat\"] or self.active[\"vert\"]", "            self.monitor_lost or False"),
 "no monitor-lost verdict": (C, "            self.monitor_lost or self.active[\"lat\"]", "            self.active[\"lat\"]"),
 "IL attitude not watched": (C, '''        lost += [k for k in ("ILAROLL", "ILAPITCH", "ILDATUM") if il[k] is None]\n''', ""),
 "heartbeat not stopped": (C, '''        if self.limit:
            return
        if self.hbeat is None:''', '''        if self.hbeat is None:'''),
 "limit not held to ack": (C, "        if self.limit and not self.disc_latched:", "        if self.limit:"),
 "moving rule off in NAV": (C, 'MOVING_TARGET_MODES = ("GPS",)', 'MOVING_TARGET_MODES = ()'),
 "moving rule in HDG too": (C, 'MOVING_TARGET_MODES = ("GPS",)', 'MOVING_TARGET_MODES = ("GPS", "HDG")'),
 "moving rule for every target": (M, "        if moving_ok and abs(wrap180(deg - self.anchor))", "        if abs(wrap180(deg - self.anchor))"),
 "hold rule on a moving target": (M, "        if self.moved is not None and now - self.moved < TARGET_STEADY_S:", "        if False:"),
 "moving: no wrong-way rule": (M, """        if self.wrong.held(away, now) >= WRONG_WAY_S:
            return "wrong", "turning the wrong way"
        if self.idle""", """        if False:
            return "wrong", "turning the wrong way"
        if self.idle"""),
 "moving: no no-bank rule": (M, "        if self.idle.held(not toward, now) >= TURN_EXPECT_S:", "        if False:"),
 "lateral check not AP MISTRACK": (C, "            self.monitor_lost or self.active[\"lat\"] or self.active[\"vert\"]", "            self.monitor_lost or self.active[\"vert\"]"),
 "comparison not AP MISTRACK": (C, "            or self.active[\"compare\"] or True in", "            or True in"),
}
def run():
    return subprocess.run(["timeout","500","python3","-m","pytest","-q","-o","addopts=","-p","no:cacheprovider","tests/plugins/guidance/test_monitors.py"],env=env,capture_output=True,text=True)
# A first run with no mutant must pass, or a broken kit (no qtlibs, an import
# error) would print "NO TEST FAILED" for every mutant.
r=run()
if r.returncode != 0:
    sys.exit("baseline run failed, no mutant applied:\n" + (r.stdout + r.stderr)[-2000:])
only = sys.argv[1:]
for name,(f,a,b) in mutants.items():
    if only and name not in only: continue
    src=open(f).read(); assert src.count(a)==1, name
    open(f,"w").write(src.replace(a,b))
    try:
        r=run()
        failed=[l.split("::")[1].split(" ")[0] for l in r.stdout.splitlines() if l.startswith("FAILED")]
        print("%-32s %s" % (name, ", ".join(failed) or "NO TEST FAILED"), flush=True)
    finally:
        open(f,"w").write(src)
