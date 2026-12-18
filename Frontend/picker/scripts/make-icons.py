"""Generate the picker app's home-screen icons. Doc 05 §2.1.

**These are placeholders.** the client's logo is black type with red accent stripes on
white; this draws that shape rather than the artwork, because the artwork is not
in this repository. When the client supplies the real file, replace the PNGs in
`public/` — nothing else needs to change, and this script can go.

Run by hand, not from the build. Two reasons: an icon changes roughly never, and
the only Python environment on this machine with Pillow in it is the backend's,
which the frontend build has no business reaching into.

    cd Backend && uv run python ../Frontend/picker/scripts/make-icons.py

Three files come out, and the third is the one people forget:

* `icon-192.png`, `icon-512.png` — the plain icons.
* `icon-maskable-512.png` — Android crops an icon to whatever shape the launcher
  uses, which can be a circle. A design that fills the square loses its corners,
  so the maskable variant keeps everything inside the middle 80% and lets the
  background take the trimming.
"""

from __future__ import annotations

import pathlib

from PIL import Image, ImageDraw, ImageFont

PUBLIC = pathlib.Path(__file__).resolve().parent.parent / "public"

# The palette, from `shared/src/ui/theme.css`. Written out rather than parsed:
# this runs once in a blue moon and a CSS parser here would be the fragile part.
INK = (23, 23, 23)  # neutral-900, the logo's black
RED = (227, 30, 36)  # the client red
PAPER = (255, 255, 255)

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if pathlib.Path(path).exists():
            return ImageFont.truetype(path, size)
    raise SystemExit(
        "No bold sans font found. Add one to FONT_CANDIDATES, or drop a real "
        "artwork into public/ and delete this script."
    )


def draw_icon(size: int, *, maskable: bool) -> Image.Image:
    image = Image.new("RGB", (size, size), INK)
    canvas = ImageDraw.Draw(image)

    # A launcher may crop to a circle. Everything meaningful stays inside the
    # middle 80% so nothing important is what gets trimmed.
    safe = size * 0.8 if maskable else size
    # ...and inside that, the mark takes 82% of the width, so it has air around
    # it rather than running to the edge. Measured rather than assumed: the
    # first attempt computed the pieces from fixed fractions, the total came out
    # wider than the canvas, and the A fell off the right-hand side.
    target = safe * 0.82

    # Proportions of the mark itself, in arbitrary units, scaled to fit below.
    stripe_w, gap, lean, stripe_h, spacing, cap = 7.0, 5.0, 9.0, 46.0, 8.0, 46.0

    probe = _font(100)
    text_at_100 = canvas.textlength("WMS", font=probe)
    width_at_1 = (stripe_w * 2 + gap) + spacing + text_at_100 * (cap / 100)
    unit = target / width_at_1

    font = _font(max(1, int(cap * unit)))
    text_w = canvas.textlength("WMS", font=font)
    block_w = (stripe_w * 2 + gap) * unit

    left = (size - (block_w + spacing * unit + text_w)) / 2
    middle = size / 2
    half_h = stripe_h * unit / 2

    for index in range(0):  # no stripes: plain wordmark
        x = left + index * (stripe_w + gap) * unit
        canvas.polygon(
            [
                (x + lean * unit, middle - half_h),
                (x + (lean + stripe_w) * unit, middle - half_h),
                (x + stripe_w * unit, middle + half_h),
                (x, middle + half_h),
            ],
            fill=RED,
        )

    canvas.text(
        (size / 2, middle),
        "WMS",
        font=font,
        fill=PAPER,
        anchor="mm",
    )
    return image


def main() -> None:
    PUBLIC.mkdir(parents=True, exist_ok=True)
    for name, size, maskable in [
        ("icon-192.png", 192, False),
        ("icon-512.png", 512, False),
        ("icon-maskable-512.png", 512, True),
    ]:
        draw_icon(size, maskable=maskable).save(PUBLIC / name, "PNG")
        print("wrote", PUBLIC / name)


if __name__ == "__main__":
    main()
