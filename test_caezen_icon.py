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


def white_share(img) -> float:
    """The share of the image's pixels that are near-white (the letters)."""
    px = list(img.convert("RGBA").get_flattened_data())
    return sum(1 for p in px if p[3] > 200 and min(p[:3]) >= 225) / len(px)


def test_corners_are_transparent_and_the_body_is_steel_teal(built):
    img = dict((w, im) for w, _, im in ico_entries(built / "caezen.ico"))[256]

    assert img.getpixel((0, 0))[3] == 0  # outside the rounded corner
    r, g, b, a = img.getpixel((20, 128))  # inside the square, left of the letters
    assert a == 255 and (r, g, b) == (100, 157, 174)


def test_the_letters_are_white_at_every_size(built):
    for w, _, img in ico_entries(built / "caezen.ico"):
        assert white_share(img) > 0.08, f"the {w} px icon has almost no white letters"


def test_the_ui_mark_is_a_64_px_copy_of_the_icon(built):
    img = Image.open(built / "ui" / "caezen-mark.png")

    assert img.size == (64, 64) and img.mode == "RGBA"
    assert img.getpixel((0, 0))[3] == 0 and white_share(img) > 0.08


def test_the_badge_icon_is_an_orange_dot_with_a_white_ring_at_16_and_32_px(built):
    entries = ico_entries(built / "caezen-badge.ico")

    assert [w for w, _, _ in entries] == [16, 32]
    for w, _, img in entries:
        assert img.getpixel((0, 0))[3] == 0  # the corner is outside the dot
        r, g, b, a = img.getpixel((w // 2, w // 2))
        assert a == 255 and (r, g, b) == (232, 89, 12)
        edge = img.getpixel((w // 2, 0))  # the top of the ring
        assert edge[3] > 200 and min(edge[:3]) >= 200
