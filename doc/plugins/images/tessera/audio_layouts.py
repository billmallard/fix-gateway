"""The audio page's layouts for the firmware renderer (AUD2, AER-7458; AUD0d,
AER-8024, without the RADIOS key; AUD0e, AER-8182, the AUX input).

Writes one layout JSON per state, and the seven-page rail, into the directory
given, from the shipped config/tessera/audio.yaml and the plugin's own Page
and protocol code.  Run from a fix-gateway checkout with pyserial on the path:

    PYTHONPATH=src python3 doc/plugins/images/tessera/audio_layouts.py $D

The states are the audio plugin's state keys as section 6.1 of
doc/audio_panel_keys.md gives them at first boot, then changed as each
name says.
"""

import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page

H = 4  # variables.yaml h, the shipped default


def first_boot():
    v = {"AUDMODE": 3, "AUDSQL": 3, "AUDPATH": 0, "AUDCMD": ""}
    for s in range(1, H + 1):
        crew = s <= 2
        v.update(
            {
                "AUD%dMIC" % s: 1 if crew else 0,
                "AUD%dCOM1" % s: True,
                "AUD%dCOM2" % s: False,
                "AUD%dNAV1" % s: False,
                "AUD%dNAV2" % s: False,
                "AUD%dADF1" % s: False,
                "AUD%dMKR" % s: crew,
                "AUD%dALRT" % s: crew,
                "AUD%dISO" % s: False,
                "AUD%dVOL" % s: -12,
                "AUD%dALRTV" % s: 10,
                "AUD%dAUX" % s: False,
                "AUD%dAUXV" % s: -12,
            }
        )
    return v


RECEIVERS = ("COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR")


def radios_off(v, mode, stations):
    # A mode press's preset (AUD0d): radios off is every receiver off.
    v["AUDMODE"] = mode
    for s in stations:
        for r in RECEIVERS:
            v["AUD%d%s" % (s, r)] = False


def iso(v):
    # MODE ISO: the copilot and the passengers off the radios (D3).
    radios_off(v, 1, range(2, H + 1))


def crew(v):
    # MODE CREW: the passengers off the radios.
    radios_off(v, 2, range(3, H + 1))


# name: (view, station, changes to the first-boot state, keys read old)
STATES = {
    "audio_pilot": ("LISTEN", 1, {"AUDPATH": 3}, ()),
    "audio_copilot_iso": ("LISTEN", 2, {"AUDPATH": 3, "_iso": True}, ()),
    "audio_passenger": (
        "LISTEN",
        3,
        {"AUDPATH": 3, "_crew": True, "AUD3ALRT": True, "AUD3ISO": True, "AUD3AUX": True},
        (),
    ),
    "audio_levels": (
        "LEVELS",
        1,
        {"AUDPATH": 3, "AUD1VOL": -18, "AUD1ALRTV": 6, "AUD1AUXV": -20},
        (),
    ),
    # The AUX input (AUD0e): the pilot's seat hearing it, in both views.
    "audio_aux_listen": ("LISTEN", 1, {"AUDPATH": 3, "AUD1AUX": True, "AUD1AUXV": -20}, ()),
    "audio_aux_levels": ("LEVELS", 1, {"AUDPATH": 3, "AUD1AUX": True, "AUD1AUXV": -20}, ()),
    "audio_analog": ("LISTEN", 1, {"AUDPATH": 2}, ()),
    "audio_unknown": ("LISTEN", 1, {"AUDPATH": 4}, ()),
    "audio_pending": ("LISTEN", 1, {"AUDPATH": 5, "AUD1NAV1": True}, ()),
    "audio_nodata": ("LISTEN", 1, {"AUDPATH": 3}, ("AUDPATH",)),
}

RAIL = [
    ("MAP", "lc:e110"),
    ("AUTOPILOT", "lc:e1de"),
    ("FPL", "lc:e53e"),
    ("COM", "lc:e142"),
    ("NAV", "lc:e09b"),
    ("AUDIO", "lc:e0f1"),
]


def main(out):
    page = Page.load("src/fixgw/config/tessera/audio.yaml")
    page.set_station_count(H)
    for name, (view, station, changes, old) in STATES.items():
        v = first_boot()
        if changes.get("_iso"):
            iso(v)
        if changes.get("_crew"):
            crew(v)
        v.update({k: x for k, x in changes.items() if not k.startswith("_")})

        def read(key, v=v, old=old):
            return (v[key], False, key in old, False, False, False)

        state = page.initial_state()
        state.view, state.station = view, station
        with open("%s/%s.json" % (out, name), "w") as f:
            f.write(protocol.layout_payload(page.buttons(read, state)))
    with open("%s/rail_audio.json" % out, "w") as f:
        f.write(protocol.rail_line(RAIL)[len("AD_RAIL ") :])


if __name__ == "__main__":
    main(sys.argv[1])
