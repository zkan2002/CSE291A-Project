"""Check the compiled final report against the course's layout rules (no LaTeX needed).

Usage:  python -m uv run python scripts/final_report_pdf_check.py docs/reports/final/final-report.pdf

For every page it rasterises the PDF (pdftoppm, 100 dpi) and reports the extent of all
non-white pixels, split into the 7 in x 9 in text block (x 0.75-7.75 in, y 1.0-10.0 in on US
letter) and anything outside it. Only the page number is expected outside the block, centred
below it. Requires poppler's pdftoppm and Pillow.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

DPI = 100
BLOCK = (0.75, 1.0, 7.75, 10.0)  # left, top, right, bottom, inches


def extent(img: Image.Image, box: tuple[int, int, int, int]):
    crop = img.crop(box).convert("L").point(lambda v: 255 if v < 245 else 0)
    bb = crop.getbbox()
    if bb is None:
        return None
    return (bb[0] + box[0], bb[1] + box[1], bb[2] + box[0], bb[3] + box[1])


def main(pdf: str) -> int:
    ok = True
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-r", str(DPI), "-png", pdf, str(Path(d) / "p")], check=True)
        pages = sorted(Path(d).glob("p-*.png"), key=lambda p: int(p.stem.split("-")[1]))
        for path in pages:
            img = Image.open(path)
            w, h = img.size
            full = extent(img, (0, 0, w, h))
            # One pixel of tolerance on each side: anti-aliasing of a glyph edge that lies
            # exactly on the block boundary.
            l, t, r, b = (round(v * DPI) for v in BLOCK)
            l, t, r, b = l - 1, t - 1, r + 1, b + 1
            outside = []
            pn_l, pn_r = round(4.0 * DPI), round(4.5 * DPI)  # page-number band, centred
            for name, box in (("left", (0, 0, l, h)), ("right", (r, 0, w, h)),
                              ("above", (l, 0, r, t)),
                              ("below-left", (l, b, pn_l, h)), ("below-right", (pn_r, b, r, h)),
                              ("below", (pn_l, b, pn_r, h))):
                e = extent(img, box)
                if e:
                    outside.append((name, tuple(round(v / DPI, 2) for v in e)))
            fx = tuple(round(v / DPI, 2) for v in full) if full else None
            # The page number is the only allowed content outside: below the block, centred, small.
            bad = [o for o in outside
                   if not (o[0] == "below" and abs((o[1][0] + o[1][2]) / 2 - 4.25) < 0.2
                           and o[1][3] - o[1][1] < 0.2)]
            status = "OK" if not bad else "OUTSIDE BLOCK"
            ok &= not bad
            print(f"{path.stem}: ink extent (in) {fx}; outside block: {outside or 'none'} -> {status}")
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
