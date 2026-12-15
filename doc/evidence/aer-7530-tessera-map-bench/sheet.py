"""bench_strip.png: for each key's first press, the glass's map pane (x11grab,
layer panel open, cropped to x 1250-1920 and halved) above the panel as the
firmware's renderer draws the layout the page showed then (a third)."""
import glob, os, sys
from PIL import Image, ImageDraw, ImageFont
d = sys.argv[1] if len(sys.argv) > 1 else "."
cases = sorted(os.path.basename(p)[:-6] for p in glob.glob(d + "/frames/*_1.png"))
try:
    font = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
except OSError:
    font = ImageFont.load_default()
W, GH, PH, TOP, GAP = 335, 540, 198, 34, 8
sheet = Image.new("RGB", (len(cases) * (W + GAP) - GAP, TOP + GH + GAP + PH), (255, 255, 255))
dr = ImageDraw.Draw(sheet)
for i, c in enumerate(cases):
    x = i * (W + GAP)
    g = Image.open("%s/frames/%s_1.png" % (d, c)).convert("RGB").crop((1250, 0, 1920, 1080)).resize((W, GH), Image.LANCZOS)
    p = Image.open("%s/panel/%s_1.png" % (d, c)).convert("RGB")
    p = p.resize((W, round(p.height * W / p.width)), Image.LANCZOS)
    sheet.paste(g, (x, TOP))
    sheet.paste(p, (x, TOP + GH + GAP))
    key_id, key = c.split("_", 1)
    dr.text((x + 4, 4), "key %d: %s" % (int(key_id), key), fill=(0, 0, 0), font=font)
sheet.save(d + "/bench_strip.png")
print(sheet.size, cases)
