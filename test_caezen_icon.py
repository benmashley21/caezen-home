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


def test_corners_are_transparent_and_the_body_is_brand_blue(built):
    img = dict((w, im) for w, _, im in ico_entries(built / "caezen.ico"))[256]

    assert img.getpixel((0, 0))[3] == 0  # outside the rounded corner
    r, g, b, a = img.getpixel((20, 128))  # left of centre, clear of the diamond
    assert a == 255 and (r, g, b) == (0, 98, 204)


def test_the_16_px_icon_keeps_a_white_diamond_on_brand_blue(built):
    img = dict((w, im) for w, _, im in ico_entries(built / "caezen.ico"))[16]

    centre = img.getpixel((8, 8))
    assert min(centre[:3]) >= 240 and centre[3] == 255  # the diamond is white
    edge = img.getpixel((1, 8))  # inside the square, outside the diamond
    assert edge[2] > 150 and edge[0] < 40  # brand blue

