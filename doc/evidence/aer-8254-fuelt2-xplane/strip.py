"""Build tank_gauges.png from frames/: the L Fuel and R Fuel bars cropped
from each x11grab, dev on the top row and this branch below, one column per
tank setting. Run: python3 strip.py (Pillow)."""
from PIL import Image, ImageDraw

STEPS = ["42gal", "20gal", "4gal", "3gal", "2gal"]
BOX = (1270, 515, 1470, 720)          # L Fuel and R Fuel on the Engine tab
W, H, TOP, LEFT = BOX[2] - BOX[0], BOX[3] - BOX[1], 28, 70
im = Image.new("RGB", (LEFT + W * len(STEPS), TOP + 2 * H), "black")
d = ImageDraw.Draw(im)
for c, step in enumerate(STEPS):
    d.text((LEFT + c * W + 60, 8), "X-Plane " + step.replace("gal", " gal"), fill="white")
    for r, side in enumerate(("dev", "br")):
        im.paste(Image.open("frames/%s_%s.png" % (step, side)).crop(BOX), (LEFT + c * W, TOP + r * H))
d.text((8, TOP + H // 2), "dev", fill="white")
d.text((8, TOP + H + H // 2), "branch", fill="white")
im.save("tank_gauges.png")
