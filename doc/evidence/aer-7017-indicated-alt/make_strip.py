"""Crop the altimeter tape from capture.py's frames into one strip.

    python3 make_strip.py <capture out dir> tape_strip.png
"""

import sys

from PIL import Image, ImageDraw, ImageFont

COLS = [
    ("base_end", "29.93, start"),
    ("up_3s", "30.18, +3 s"),
    ("down_3s", "29.68, +3 s"),
    ("back_3s", "29.93, +3 s"),
]
ROWS = [
    ("branch", ["This branch:", "ALT = the sim's", "altimeter"]),
    ("bench", ["Bench gateway:", "ALT = elevation", "(the old mapping)"]),
]
BOX = (1005, 55, 1190, 650)  # the tape, the VSI and the baro box at 1920x1080


def font(size):
    try:
        from matplotlib import font_manager

        return ImageFont.truetype(font_manager.findfont("DejaVu Sans"), size)
    except Exception:
        return ImageFont.load_default()


def main(src, dst):
    w, h = BOX[2] - BOX[0], BOX[3] - BOX[1]
    label, top, gap = 190, 40, 10
    f = font(18)
    out = Image.new("RGB", (label + len(COLS) * (w + gap), top + len(ROWS) * (h + gap)), "white")
    d = ImageDraw.Draw(out)
    for j, (_, title) in enumerate(COLS):
        d.text((label + j * (w + gap) + 5, 10), title, fill="black", font=f)
    for i, (row, lines) in enumerate(ROWS):
        y = top + i * (h + gap)
        for k, line in enumerate(lines):
            d.text((8, y + h // 2 - 36 + k * 26), line, fill="black", font=f)
        for j, (col, _) in enumerate(COLS):
            frame = Image.open(f"{src}/{col}_{row}.png").convert("RGB")
            out.paste(frame.crop(BOX), (label + j * (w + gap), y))
    out.save(dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
