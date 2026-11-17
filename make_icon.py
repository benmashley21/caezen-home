"""Draws the Caezen Home app icon: a rounded brand-blue square with a white diamond (◆).

Every size is drawn on its own at 8x and reduced once, so the 16 px image is not a shrunken 256 px.
A navy strip along the bottom gives the subtle inner edge. Writes caezen.ico (16 to 256 px, one
PNG-encoded entry per size) and caezen.png (256 px) into this folder.

Run: .venv\\Scripts\\python.exe make_icon.py
"""
import io
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HOME = Path(__file__).resolve().parent
DEFAULT_OUT = HOME
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
BRAND = (0, 98, 204, 255)  # #0062cc
NAVY = (26, 42, 74, 255)  # #1a2a4a
WHITE = (255, 255, 255, 255)
SUPERSAMPLE = 8


def draw(size: int) -> Image.Image:
    big = size * SUPERSAMPLE
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw_ = ImageDraw.Draw(img)
    radius = round(big * 0.22)
    edge = round(big * 0.06)
    draw_.rounded_rectangle((0, 0, big - 1, big - 1), radius=radius, fill=NAVY)
    draw_.rounded_rectangle((0, 0, big - 1, big - 1 - edge), radius=radius, fill=BRAND)
    cx, cy = big / 2, (big - edge) / 2
    half = big * 0.30
    draw_.polygon([(cx, cy - half), (cx + half, cy), (cx, cy + half), (cx - half, cy)], fill=WHITE)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def write_ico(path: Path, images: list) -> None:
    blobs = []
    for img in images:
        buf = io.BytesIO()
        img.save(buf, "PNG")
        blobs.append(buf.getvalue())
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    directory = b""
    for img, blob in zip(images, blobs):
        w = img.width if img.width < 256 else 0
        directory += struct.pack("<BBBBHHII", w, w, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    path.write_bytes(header + directory + b"".join(blobs))


def main(out_dir: Path = DEFAULT_OUT) -> None:
    out_dir = Path(out_dir)
    images = [draw(size) for size in SIZES]
    write_ico(out_dir / "caezen.ico", images)
    images[-1].save(out_dir / "caezen.png", "PNG")


if __name__ == "__main__":
    main()
    print("wrote caezen.ico and caezen.png to", DEFAULT_OUT, file=sys.stdout)
