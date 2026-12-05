"""Rotating a photo by right angles.

``rotation`` is in degrees clockwise, one of 0 / 90 / 180 / 270 (``normalize_rotation``).
"""
from __future__ import annotations

from PIL import Image

# clockwise degrees -> PIL transpose (PIL's ROTATE_* turn counter-clockwise)
_TRANSPOSE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def normalize_rotation(degrees: int) -> int:
    """``degrees`` as one of 0 / 90 / 180 / 270; ValueError when not a multiple of 90."""
    if degrees % 90:
        raise ValueError(f"rotation must be a multiple of 90, got {degrees}")
    return degrees % 360


def rotate_image(img: Image.Image, rotation: int) -> Image.Image:
    """A copy of ``img`` turned ``rotation`` degrees clockwise (0 returns ``img`` itself)."""
    rotation = normalize_rotation(rotation)
    if rotation == 0:
        return img
    return img.transpose(_TRANSPOSE[rotation])
