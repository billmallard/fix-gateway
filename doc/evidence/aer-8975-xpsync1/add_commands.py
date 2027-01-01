"""XPSYNC1 (AER-8975): the tagged commands line added to the Beelink's
xplane.yaml.custom, as this branch's sitlbench.py install would, without
install's binary copy. Run with ~/sitlbench/bin on the path."""
import os
import re
import sys

sys.path.insert(0, os.path.expanduser("~/sitlbench/bin"))
import sitlbench as sb  # noqa: E402

path = sb.XPLANE_YAML + ".custom"
text = sb.read(path)
if not re.search(r"^\s*commands:.*" + re.escape(sb.TAG), text, re.M):
    sb.write_file(path, sb.add_commands_line(text))
    print("commands line added")
print(sb.read(path))
print("targets_only", sb.targets_only())
