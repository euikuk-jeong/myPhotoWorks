"""Unit tests for core.orientation — rotating a photo by right angles."""
from __future__ import annotations

import pytest
from PIL import Image

from myphotoworks.core.orientation import normalize_rotation, rotate_image

RED = (255, 0, 0)
GREY = (128, 128, 128)


def marked_image(size=(100, 50)) -> Image.Image:
    """Grey image with a red 10x10 marker in the top-left corner."""
    img = Image.new("RGB", size, GREY)
    img.paste(RED, (0, 0, 10, 10))
    return img


def marker_corner(img: Image.Image) -> str:
    w, h = img.size
    corners = {
        "top-left": (2, 2), "top-right": (w - 3, 2),
        "bottom-left": (2, h - 3), "bottom-right": (w - 3, h - 3),
    }
    return next(name for name, xy in corners.items() if img.getpixel(xy) == RED)


# ---------------------------------------------------------------------------
# normalize_rotation / rotate_image
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("deg", "expected"), [
    (0, 0), (90, 90), (360, 0), (450, 90), (-90, 270), (-180, 180), (-360, 0),
])
def test_normalize_rotation(deg, expected):
    assert normalize_rotation(deg) == expected


@pytest.mark.parametrize("deg", [45, 100, -30])
def test_normalize_rotation_rejects_non_right_angles(deg):
    with pytest.raises(ValueError):
        normalize_rotation(deg)


def test_rotate_zero_returns_same_size_and_pixels():
    img = marked_image()
    out = rotate_image(img, 0)
    assert out.size == (100, 50)
    assert marker_corner(out) == "top-left"


def test_rotate_90_is_clockwise():
    """90 = clockwise: landscape 100x50 becomes portrait 50x100, top-left goes top-right."""
    out = rotate_image(marked_image(), 90)
    assert out.size == (50, 100)
    assert marker_corner(out) == "top-right"


def test_rotate_180():
    out = rotate_image(marked_image(), 180)
    assert out.size == (100, 50)
    assert marker_corner(out) == "bottom-right"


def test_rotate_270_is_counter_clockwise():
    out = rotate_image(marked_image(), 270)
    assert out.size == (50, 100)
    assert marker_corner(out) == "bottom-left"


def test_rotate_negative_same_as_270():
    assert marker_corner(rotate_image(marked_image(), -90)) == "bottom-left"


def test_rotate_does_not_mutate_input():
    img = marked_image()
    rotate_image(img, 90)
    assert img.size == (100, 50)
    assert marker_corner(img) == "top-left"
