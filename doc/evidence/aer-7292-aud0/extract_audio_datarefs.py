"""Print X-Plane's audio-panel datarefs from Laminar's master list (AUD0, AER-7292).

    curl -sS -o datarefs.json \
      https://developer.x-plane.com/wp-content/plugins/datarefs-app/datarefs.json
    python3 extract_audio_datarefs.py datarefs.json > audio_datarefs.txt
"""
import json
import re
import sys

NAME = re.compile(r"radios/actuators/audio_|radios/actuators/marker_sens|"
                  r"switches/audio_panel_out|switches/marker_panel_out|"
                  r"radios/marker_audio_working|operation/sound/.*_volume_ratio$|"
                  r"PTT_ATC_or_intercom|radios_are_copilot|has_headset_on")


def leaves(node):
    if "children" in node:
        for child in node["children"]:
            yield from leaves(child)
    else:
        yield node


def version(text):
    return tuple(int(p) for p in (text or "0").split(".") if p.isdigit())


def main(path):
    refs = list(leaves(json.load(open(path))["drefs"]))
    newest = max(version(r.get("version_min")) for r in refs)
    print("# %d datarefs in the list; newest version_min %s"
          % (len(refs), ".".join(map(str, newest))))
    print("# name\ttype\taccess\tunits\tstatus\tversion_min\tversion_max\tdescription")
    for r in refs:
        if NAME.search(r["name"]):
            print("\t".join(str(r.get(f) or "") for f in (
                "name", "value_type", "access_mode", "value_units", "status",
                "version_min", "version_max")) + "\t"
                + (r.get("description") or "").replace("\n", " "))


if __name__ == "__main__":
    main(sys.argv[1])
