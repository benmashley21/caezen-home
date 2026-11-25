"""Tests for make_icon.py: the generated caezen.ico and caezen.png.

Each ICO entry is decoded and checked, so a missing size or a 16 px image that is only a shrunken
256 px would show up here.
"""
import io
import struct
from pathlib import Path

import pytest
from PIL import Image

import make_icon

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]


def ico_entries(path: Path) -> list:
    """Returns [(width, height, decoded PIL image)] for each entry of an ICO file."""
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1), "not an ICO file"
    entries = []
    for i in range(count):
        w, h, _colours, _res, _planes, _bpp, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        blob = data[offset:offset + size]
        assert blob[:4] == b"\x89PNG", "entries are expected to be PNG-encoded"
        entries.append((w or 256, h or 256, Image.open(io.BytesIO(blob)).convert("RGBA")))
    return entries


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("icon")
    make_icon.main(out)
    return out


def test_ico_has_one_native_entry_per_requested_size(built):
    entries = ico_entries(built / "caezen.ico")

    assert [w for w, _, _ in entries] == SIZES
    for w, h, img in entries:
        assert (w, h) == (h, h) and img.size == (w, h)


def test_png_is_a_256_px_rgba_image(built):
    img = Image.open(built / "caezen.png")

    assert img.size == (256, 256)
    assert img.mode == "RGBA"


def teal_share(img) -> float:
    """The share of the image's pixels that are close to Caezen steel-teal (#649DAE)."""
    px = list(img.convert("RGBA").get_flattened_data())
    near = [p for p in px if p[3] > 200 and abs(p[0] - 100) < 30 and abs(p[1] - 157) < 30 and abs(p[2] - 174) < 30]
    return len(near) / len(px)


def test_corners_are_transparent_and_the_body_is_cream(built):
    img = dict((w, im) for w, _, im in ico_entries(built / "caezen.ico"))[256]

    assert img.getpixel((0, 0))[3] == 0  # outside the rounded corner
    r, g, b, a = img.getpixel((20, 128))  # inside the square, left of the letters
    assert a == 255 and (r, g, b) == (241, 238, 225)


def test_the_letters_are_steel_teal_at_every_size(built):
    for w, _, img in ico_entries(built / "caezen.ico"):
        assert teal_share(img) > 0.08, f"the {w} px icon has almost no steel-teal letters"
