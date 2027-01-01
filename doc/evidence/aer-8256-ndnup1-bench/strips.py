"""The strips on the PR, from the session's x11grab frames and the panel
renders (README.md).  python3 strips.py <frames dir> <panel dir> <out dir>"""

import sys

from PIL import Image

frames, panels, out = sys.argv[1:4]
GUTTER = 8


def row(images, name):
    w = sum(i.width for i in images) + GUTTER * (len(images) - 1)
    g = Image.new("RGB", (w, max(i.height for i in images)), (255, 255, 255))
    x = 0
    for im in images:
        g.paste(im, (x, 0))
        x += im.width + GUTTER
    g.save("%s/%s.png" % (out, name))


def column(images, name):
    h = sum(i.height for i in images) + GUTTER * (len(images) - 1)
    g = Image.new("RGB", (max(i.width for i in images), h), (255, 255, 255))
    y = 0
    for im in images:
        g.paste(im, (0, y))
        y += im.height + GUTTER
    g.save("%s/%s.png" % (out, name))


TRK = ["t1_arc", "t2_ctr", "t3_off", "t4_arc"]
NUP = ["n0_arc_held", "n1_ctr", "n2_off", "n3_ctr", "n4_off"]
BACK = ["r0_trkup_off", "r1_arc", "r2_nup_arc"]
# The map tab, 1:1: x 1248 to 1920, the top 1050 rows.
glass = lambda n: Image.open("%s/%s.png" % (frames, n)).crop((1248, 0, 1920, 1050))  # noqa: E731
# The panel's bottom row, ids 13 to 18, 1:1.
panel = lambda n: Image.open("%s/panel_%s.png" % (panels, n)).crop((100, 408, 1010, 584))  # noqa: E731
row([glass(n) for n in TRK], "glass_trkup_strip")
row([glass(n) for n in NUP], "glass_nup_strip")
row([glass(n) for n in BACK], "glass_flip_strip")
column([panel(n) for n in TRK], "panel_trkup_rows")
column([panel(n) for n in NUP], "panel_nup_rows")
column([panel(n) for n in BACK], "panel_flip_rows")
Image.open("%s/panel_n0_arc_held.png" % panels).save("%s/panel_nup_arc.png" % out)
