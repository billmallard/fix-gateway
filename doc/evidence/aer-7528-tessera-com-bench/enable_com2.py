"""Bench-only (AER-7528 run 2): enable the COM2 block of pyEfis's RADIO screen.

    python3 enable_com2.py ~/makerplane/pyefis/config/screens/radio.yaml

Stock pyEfis ships the screen's second RADIO_COMBINED include (radio_id 2)
with `disabled: true`, so no showing screen has an editable COM2 standby and
the COM2 STANDBY key's TSBTN152 gives the knob nowhere.  This deletes that one
line; session.sh stop restores the file from its backup.
"""
import sys

p = sys.argv[1]
lines = open(p).read().split("\n")
i = next(n for n, line in enumerate(lines) if "radio_id: 2" in line)
j = max(n for n in range(i) if lines[n].strip() == "disabled: true")
assert i - j <= 2, (i, j)
del lines[j]
open(p, "w").write("\n".join(lines))
