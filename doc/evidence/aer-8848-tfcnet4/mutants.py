#!/usr/bin/env python3
# TFCNET4 (AER-8848): planted faults, and the traffic select tests that
# catch each.  Run from the repository root with the test environment set;
# every line should read KILLED.  Each fault is applied to a copy of the
# file, the tests are run, and the file is put back.
import shutil, subprocess, sys

# The config-shape test is left out, so each fault must be caught by a
# behaviour test, not by the shipped rows being compared to themselves.
TESTS = ["tests/plugins/compute/test_traffic_select.py", "--deselect",
         "tests/plugins/compute/test_traffic_select.py::"
         "test_the_select_covers_the_whole_block_from_both_slots"]
MUTANTS = [
    ("the empty-first write skipped", "src/fixgw/plugins/compute.py",
     "                for canon, value in empty.items():\n",
     "                for canon, value in {}.items():\n"),
    ("the receiver not preferred", "src/fixgw/config/connections/compute.yaml",
     "        priority: [1, 2]\n        healthy: [TFCCOUNT]",
     "        priority: [2, 1]\n        healthy: [TFCCOUNT]"),
    ("liveness not checked", "src/fixgw/config/connections/compute.yaml",
     "        healthy: [TFCCOUNT]\n", "        healthy: []\n"),
    ("no settle on the return", "src/fixgw/config/connections/compute.yaml",
     "        healthy: [TFCCOUNT]\n        settle: 10.0", "        healthy: [TFCCOUNT]\n        settle: 0.0"),
    ("TFCSRC not copied", "src/fixgw/config/connections/compute.yaml",
     '        TFCSRC: ["TFS1_SRC", "TFS2_SRC"]\n', ""),
    ("TGT copied before its fields", "src/fixgw/config/connections/compute.yaml",
     '        TFCkTGT: ["TFS1_kTGT", "TFS2_kTGT"]\n', ""),
    ("the writer does not empty its slot at start", "src/fixgw/plugins/stratux/traffic.py",
     '            self._item(slot.n, "TGT").set(EMPTY, bad=False, fail=False)\n        self.by_ident',
     '            pass\n        self.by_ident'),
    ("the writer writes the TFC block, not its slot", "src/fixgw/plugins/stratux/traffic.py",
     "        self.prefix = BLOCK if slot is None else slot_prefix(slot)",
     "        self.prefix = BLOCK"),
]

fails = 0
for name, path, old, new in MUTANTS:
    text = open(path).read()
    if old not in text:
        print("NOT APPLIED  %s" % name)
        fails += 1
        continue
    if name == "TGT copied before its fields":
        # move the TGT row to the top of the group instead of deleting it
        new_text = text.replace(old, "").replace(
            '      group:\n        TFCkADDR:', '      group:\n' + old + '        TFCkADDR:')
    else:
        new_text = text.replace(old, new, 1)
    shutil.copy(path, path + ".orig")
    try:
        open(path, "w").write(new_text)
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-o", "addopts=", "-x",
                            "-p", "no:cacheprovider"] + TESTS, capture_output=True, text=True)
    finally:
        shutil.move(path + ".orig", path)
    killed = r.returncode != 0
    fails += not killed
    first = next((ln for ln in r.stdout.splitlines() if ln.startswith("FAILED")), "")
    print("%s  %s  %s" % ("KILLED   " if killed else "SURVIVED ", name, first))
sys.exit(1 if fails else 0)
