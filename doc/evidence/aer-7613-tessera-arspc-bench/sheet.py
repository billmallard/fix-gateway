"""The AER-7613 bench strip: for each step, the glass's map pane (x 1260 to
1920, y 25 to 1045 of the 1920x1080 grab) at half size, above the panel's
layout at that moment drawn by the firmware's renderer, at 0.3 of its size.

    python3 sheet.py <run dir> <dir of the renders, <case>.ppm>
"""
import os
import sys

from PIL import Image, ImageDraw

run, renders = sys.argv[1], sys.argv[2]
CASES = ("1_start_off", "2_arspc_pressed_on", "3_arspc_pressed_off",
         "5_glass_airspace_on", "6_glass_airspace_off")
cols = []
for n in CASES:
    glass = Image.open(os.path.join(run, "frames", n + ".png")).convert("RGB").crop((1260, 25, 1920, 1045))
    glass = glass.resize((glass.width // 2, glass.height // 2), Image.LANCZOS)
    panel = Image.open(os.path.join(renders, n + ".ppm")).convert("RGB")
    panel = panel.resize((int(panel.width * 0.3), int(panel.height * 0.3)), Image.LANCZOS)
    col = Image.new("RGB", (max(glass.width, panel.width), glass.height + panel.height + 30), (255, 255, 255))
    ImageDraw.Draw(col).text((4, 4), n, fill=(0, 0, 0))
    col.paste(glass, (0, 20))
    col.paste(panel, (0, glass.height + 28))
    cols.append(col)
w = sum(c.width for c in cols) + 8 * (len(cols) - 1)
sheet = Image.new("RGB", (w, max(c.height for c in cols)), (255, 255, 255))
x = 0
for c in cols:
    sheet.paste(c, (x, 0))
    x += c.width + 8
sheet.save(os.path.join(run, "bench_strip.png"))
