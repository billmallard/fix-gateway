"""AER-8182 bench run: cut the live Tessera rail to the AUDIO page alone and
set the audio plugin's mixer to none.  Writes <file>.new beside each file;
session.sh checks the YAML and moves them into place.

    python3 edit_config.py ~/makerplane/fixgw/config
"""
import sys

c = sys.argv[1]
p = c + "/connections/tessera.yaml"
lines = open(p).read().split("\n")
i = next(n for n, line in enumerate(lines) if line.startswith("  pages:"))
j = i + 1
while j < len(lines) and (lines[j].startswith("    ") or not lines[j].strip()):
    j += 1
lines[i + 1:j] = ["    - file: tessera/audio.yaml  # AER-8182 bench run: the AUDIO page alone"]
open(p + ".new", "w").write("\n".join(lines))

p = c + "/connections/audio.yaml"
s = open(p).read().replace('mixer: ""', "mixer: none  # AER-8182 bench run: gateway only")
assert "mixer: none" in s
open(p + ".new", "w").write(s)
