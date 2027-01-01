"""SITLAP1: the FMA and the flight director bars at chosen moments of a run.

Builds one pyEfis screen, offscreen, from a pyEfis tree: the autopilot mode
annunciator (`ap_annunciator`, AFC4) across the top of the attitude indicator
(`atitude_indicator`, the plain AI with no SVS, `fd_style` cross_pointer, AFC5). Each frame seeds the in-memory
FIX database from one row of a session's keys.csv (the keys at that moment,
as the gateway had them), lets the widgets settle, and grabs the screen. The
widgets' own paint code draws; nothing here draws a symbol.

    python3 render_fma.py <pyEfis tree> <run dir> <out dir> <t> [<t> ...]

t is seconds from the first engage, as strips.py's axis (less its 10 s lead).
Run with QT_QPA_PLATFORM=offscreen, PYTHONPATH=<pyEfis>/src, and a
FONTCONFIG_FILE with DejaVu.
"""
import csv
import os
import sys
import time

TREE, RUN, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
TIMES = [float(x) for x in sys.argv[4:]]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, os.path.join(TREE, "src"))
sys.path.insert(0, TREE)
os.chdir(TREE)

from PyQt6.QtWidgets import QApplication  # noqa: E402

import tools.render_instrument as ri  # noqa: E402  (its fonts and FIX patch)
import pyefis.hmi as hmi  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv[:1])
ri._load_fonts()
ri._setup_fix()
fix = ri.fix
if hmi.actions is None:
    hmi.initialize({})

# The keys as fix-gateway's database defines them (autopilot.yaml, ahrs.yaml).
TYPES = {
    "APENG": ("bool", None, None), "FDENG": ("bool", None, None),
    "YDENG": ("bool", None, None), "APALTCAP": ("bool", None, None),
    "APDISC": ("bool", None, None),
    "APLAT": ("str", None, None), "APLATARM": ("str", None, None),
    "APVERT": ("str", None, None), "APVERTARM": ("str", None, None),
    "APDISCSRC": ("str", None, None), "APMSG": ("str", None, None),
    "APCAPS": ("str", None, None),
    "APALTREF": ("int", -1000, 60000), "VSSEL": ("int", -30000, 30000),
    "IASSEL": ("float", 0.0, 999.9), "ALTSEL": ("int", -1000, 60000),
    "FDROLL": ("float", -180.0, 180.0), "FDPITCH": ("float", -90.0, 90.0),
    "ROLL": ("float", -180.0, 180.0), "PITCH": ("float", -90.0, 90.0),
    "HEAD": ("float", 0.0, 359.9), "ALT": ("float", -2000.0, 60000.0),
    "VS": ("float", -30000.0, 30000.0),
}
for key, (typ, lo, hi) in TYPES.items():
    try:
        fix.db.define_item(key, key, typ, lo, hi, "", 50000, "")
    except Exception:
        pass

rows = list(csv.DictReader(open(os.path.join(RUN, "keys.csv"))))
t_eng = next(float(r["t"]) for r in rows if r["APENG"] == "True")


def value(key, text):
    typ = TYPES[key][0]
    if typ == "bool":
        return text == "True"
    if typ == "str":
        return text
    if text in ("", "None"):
        return 0
    return int(round(float(text))) if typ == "int" else float(text)


# Keys a run before 2026-12-20 did not record, with the one value the
# guidance computer ever writes to them (no yaw damper, no armed lateral mode
# in stage 1).
ALWAYS = {"YDENG": "False", "APLATARM": ""}


def seed(row):
    row = dict(row)
    for key, v in ALWAYS.items():
        if key not in row:
            row[key], row[key + ".old"] = v, row.get("APENG.old", "0")
    for key in TYPES:
        if key not in row:
            continue
        fix.db.set_value(key, value(key, row[key]))
        it = fix.db.get_item(key)
        it.bad = it.fail = False
        # Old exactly as the gateway had it: the FD bars only show while
        # FDROLL/FDPITCH are fresh.
        it.old = row.get(key + ".old") == "1"


W, H = 520, 560
config = {
    "main": {"screenColor": "(0,0,0)", "screenWidth": W, "screenHeight": H, "nodeID": 1},
    "screens": {"TEST": {
        "module": "pyefis.screens.screenbuilder", "title": "render",
        "layout": {"rows": 56, "columns": 52},
        "instruments": [
            # No mode-change flash: a still frame would catch its off phase.
            {"type": "ap_annunciator", "row": 0, "column": 0,
             "span": {"rows": 5, "columns": 52}, "options": {"mode_flash_s": 0}},
            {"type": "atitude_indicator", "row": 6, "column": 0, "span": {"rows": 50, "columns": 52},
             "options": {"fd_style": "cross_pointer"}},
        ]}},
}
from tests.screenshots import gui  # noqa: E402

seed(rows[0])
gui.initialize(config, TREE, {}, fullscreen=False)
screen = gui.mainWindow.scr.object
screen.resize(W, H)
frames = []
for t in TIMES:
    row = min(rows, key=lambda r: abs(float(r["t"]) - (t_eng + t)))
    seed(row)
    for _ in range(60):
        app.processEvents()
        time.sleep(0.01)
    if os.environ.get("FMA_DEBUG"):
        from pyefis.instruments.autopilot.fma import ModeAnnunciator
        for w in screen.findChildren(ModeAnnunciator):
            print("debug", w.geometry(), w.ap.available, w.ap.missing, w.ap.fresh,
                  {k: (i.value, i.old, i.bad, i.fail) for k, i in w.ap._items.items()},
                  w.model.cells())
    name = os.path.join(OUT, "fma_%05.1fs.png" % t)
    frames.append((name, "t+%.0f s: %s / %s%s%s\nbank %.1f, FD %.1f; pitch %.1f, FD %.1f" % (
        t, row["APLAT"], row["APVERT"],
        ", %s armed" % row["APVERTARM"] if row["APVERTARM"] else "",
        ", capturing" if row["APALTCAP"] == "True" else "",
        float(row["ROLL"]), float(row["FDROLL"]), float(row["PITCH"]), float(row["FDPITCH"]))))
    screen.grab().save(name)
    print("%s  t=%s  %s/%s arm %s cap %s  ROLL %s FDROLL %s%s  PITCH %s FDPITCH %s" % (
        name, row["t"], row["APLAT"], row["APVERT"], row["APVERTARM"] or "-",
        row["APALTCAP"], row["ROLL"], row["FDROLL"], " (old)" if row["FDROLL.old"] == "1" else "",
        row["PITCH"], row["FDPITCH"]), flush=True)
gui.mainWindow.close()

# One sheet of the frames, each captioned with its moment and the keys.
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

n = len(frames)
fig, axes = plt.subplots(1, n, figsize=(3.4 * n, 4.6), facecolor="#fcfcfb")
for ax, (name, caption) in zip(axes if n > 1 else [axes], frames):
    ax.imshow(mpimg.imread(name))
    ax.set_axis_off()
    ax.set_title(caption, fontsize=8, color="#1a1a19", loc="left")
fig.tight_layout()
fig.savefig(os.path.join(OUT, "fma_sheet.png"), dpi=110, facecolor="#fcfcfb")
print("sheet", os.path.join(OUT, "fma_sheet.png"))
