# Build mapnm1-range-strip.png from mapnm1_probe.py's frames and probe.log:
#   python3 make_strip.py <frames dir>
# Each row is a frame's map status text (crop x 1255-1555, y 20-52, scaled
# 2x nearest-neighbour) beside its probe.log line.
import os, sys
from PIL import Image, ImageDraw

frames = sys.argv[1] if len(sys.argv) > 1 else "."
here = os.path.dirname(os.path.abspath(__file__))
rows = [l.split()[1:4:2] for l in open(os.path.join(here, "probe.log")) if l.strip()]
crops = []
for name, v in rows:
    im = Image.open(os.path.join(frames, "frame-%s.png" % name)).convert("RGB")
    im = im.crop((1255, 20, 1555, 52))
    crops.append((name, v, im.resize((im.width * 2, im.height * 2), Image.NEAREST)))
lw = 420
strip = Image.new("RGB", (lw + crops[0][2].width, sum(c[2].height for c in crops)),
                  (30, 30, 30))
d = ImageDraw.Draw(strip)
y = 0
for name, v, im in crops:
    d.text((8, y + 22), "%s  MAPRANGE %s" % (name, v), fill=(255, 255, 255))
    strip.paste(im, (lw, y))
    y += im.height
strip.save(os.path.join(here, "mapnm1-range-strip.png"))
