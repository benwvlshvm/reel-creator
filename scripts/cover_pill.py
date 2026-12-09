#!/usr/bin/env python3
"""Cover pill: a clean still + a near-black rounded pill with a teaser line.

Usage: python cover_pill.py <src.jpg> "<pill text>" <out.jpg> [--font FONT.ttf] [--frac 0.70]

Pill text must be a line ALREADY SPOKEN in the video (pull from the word-timed JSON), chosen to
tease the setup, not the outcome (no-spoiler rule). Pick the still from the caption-free base or
the raw — never a burned-caption frame — and keep the pill bottom <= ~0.86 of frame height so it
survives the profile-grid crop.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    os.path.expanduser("~/.local/share/fonts/Poppins-SemiBold.ttf"),
    os.path.expanduser("~/.fonts/Poppins-SemiBold.ttf"),
    "/Library/Fonts/Poppins-SemiBold.ttf",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts", "Poppins-SemiBold.ttf"),
]


def find_font(arg=None):
    if arg:
        return arg
    for c in FONT_CANDIDATES:
        if c and os.path.exists(c):
            return c
    sys.exit("No Poppins-SemiBold.ttf found; pass --font /path/to.ttf")


def pill(src, text, out, font, frac_y=0.70):
    im = Image.open(src).convert("RGB")
    W, H = im.size
    d = ImageDraw.Draw(im)
    fs = round(H * 0.034)
    f = ImageFont.truetype(font, fs)
    pad_x, pad_y, r = round(fs * 0.7), round(fs * 0.5), round(fs * 0.42)
    tb = d.textbbox((0, 0), text, font=f)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    bw, bh = tw + 2 * pad_x, th + 2 * pad_y
    x0 = (W - bw) // 2
    y0 = min(int(H * frac_y) - bh // 2, int(H * 0.86) - bh)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=r, fill=(12, 12, 12))
    d.text((x0 + pad_x - tb[0], y0 + pad_y - tb[1]), text, font=f, fill=(255, 255, 255))
    im.save(out, quality=94)
    print(out, im.size, "pill", bw, "x", bh)


if __name__ == "__main__":
    a = sys.argv[1:]
    font_arg = frac = None
    pos = []
    i = 0
    while i < len(a):
        if a[i] == "--font":
            font_arg = a[i + 1]; i += 2
        elif a[i] == "--frac":
            frac = float(a[i + 1]); i += 2
        else:
            pos.append(a[i]); i += 1
    if len(pos) != 3:
        sys.exit(__doc__)
    pill(pos[0], pos[1], pos[2], find_font(font_arg), frac if frac is not None else 0.70)
