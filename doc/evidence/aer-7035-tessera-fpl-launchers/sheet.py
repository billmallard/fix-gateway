"""Contact sheet of the six after-detent frames: python3 sheet.py run1 sheet.png"""
import sys
from PIL import Image

run, out = sys.argv[1], sys.argv[2]
names = ["2_fpl", "3_dto", "4_proc", "5_catalog", "6_entry", "7_menu"]
ims = [Image.open("%s/%s_2_turn.png" % (run, n)).convert("RGB") for n in names]
w, h = ims[0].size[0] // 2, ims[0].size[1] // 2
g = Image.new("RGB", (w * 3 + 16, h * 2 + 8), (255, 255, 255))
for i, im in enumerate(ims):
    g.paste(im.resize((w, h), Image.LANCZOS), ((i % 3) * (w + 8), (i // 3) * (h + 8)))
g.save(out)
