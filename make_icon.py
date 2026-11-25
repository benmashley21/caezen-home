"""Draws the Caezen Home app icon: a white CZ monogram on a rounded Caezen steel-teal square.

The letter shapes come from assets/cz-mark.png (a greyscale mask cut from the user's monogram artwork).
Every size is drawn on its own at 8x and reduced once, so the 16 px image is not a shrunken 256 px;
the smallest sizes give the letters a little more of the square so they stay readable in the tray.
Writes caezen.ico (16 to 256 px, one PNG-encoded entry per size), caezen.png (256 px), and ui/caezen-mark.png
(64 px, the logo in the title bar and Settings > About).

Run: .venv\\Scripts\\python.exe make_icon.py
"""
import io
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw

HOME = Path(__file__).resolve().parent
DEFAULT_OUT = HOME
MARK = HOME / "assets" / "cz-mark.png"
SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
UI_MARK_SIZE = 64  # shown at 20 to 40 css px, so sharp up to 150% display scaling
TEAL = (100, 157, 174, 255)  # #649DAE, Caezen steel-teal
WHITE = (255, 255, 255, 255)
SUPERSAMPLE = 8


def mark_width(size: int) -> float:
    """How much of the square's width the letters take: more at tray sizes, where detail is lost."""
    return 0.78 if size <= 24 else 0.70


def draw(size: int, mark: Image.Image) -> Image.Image:
    big = size * SUPERSAMPLE
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.22), fill=TEAL)
    w = round(big * mark_width(size))
    h = round(w * mark.height / mark.width)
    letters = mark.resize((w, h), Image.Resampling.LANCZOS)
    img.paste(Image.new("RGBA", (w, h), WHITE), ((big - w) // 2, (big - h) // 2), letters)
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
    mark = Image.open(MARK).convert("L")
    images = [draw(size, mark) for size in SIZES]
    write_ico(out_dir / "caezen.ico", images)
    images[-1].save(out_dir / "caezen.png", "PNG")
    (out_dir / "ui").mkdir(exist_ok=True)
    draw(UI_MARK_SIZE, mark).save(out_dir / "ui" / "caezen-mark.png", "PNG")


if __name__ == "__main__":
    main()
    print("wrote caezen.ico, caezen.png and ui/caezen-mark.png to", DEFAULT_OUT, file=sys.stdout)
