"""ImageProcessor — orchestrates the effect chain."""
from __future__ import annotations

import logging
import time
from datetime import datetime
from pathlib import Path

import piexif
from PIL import Image, ImageOps

from myphotoworks.core.orientation import rotate_image
from myphotoworks.models.photo_item import PhotoItem
from myphotoworks.models.settings import AppSettings, CorrectionMode, ExifFillMode
from myphotoworks.processing import effects
from myphotoworks.processing.resize import resize_by_axis

logger = logging.getLogger(__name__)


def process(
    photo_item: PhotoItem,
    settings: AppSettings,
    apply_effects: bool = True,
    *,
    source_image: Image.Image | None = None,
) -> Image.Image:
    """Apply the effect chain and return the processed image.

    apply_effects=False skips color corrections and applies only resize.

    source_image: optional pre-loaded PIL Image to skip disk I/O.

    Effect chain order:
      0. User rotation     (photo_item.rotation, after the EXIF transpose)
      1. Correction mode  (if apply_effects)
         NONE              → skip
         AUTO_LEVEL        → auto_level()
         AUTO_CONTRAST     → auto_contrast()
         AUTO_LEVEL_CONTRAST → auto_level() → auto_contrast()
         RECIPE            → apply_recipe(BUILTIN_RECIPES[recipe_name])
      2. Brightness/Contrast (if apply_effects and non-zero)
      3. Resize              (always, if resize_enabled)
    """
    t_total = time.perf_counter()

    if source_image is not None:
        image = source_image.copy()
        logger.debug("[process] image from cache (copy) %.1f ms",
                     (time.perf_counter() - t_total) * 1000)
    else:
        t0 = time.perf_counter()
        image = ImageOps.exif_transpose(Image.open(photo_item.source_path)).convert("RGB")
        logger.debug("[process] Image.open + convert %.1f ms",
                     (time.perf_counter() - t0) * 1000)

    if photo_item.rotation:
        image = rotate_image(image, photo_item.rotation)

    if apply_effects:
        mode = settings.correction_mode
        if mode == CorrectionMode.AUTO_LEVEL:
            t0 = time.perf_counter()
            image = effects.auto_level(image)
            logger.debug("[process] auto_level %.1f ms",
                         (time.perf_counter() - t0) * 1000)

        elif mode == CorrectionMode.AUTO_CONTRAST:
            t0 = time.perf_counter()
            image = effects.auto_contrast(image)
            logger.debug("[process] auto_contrast %.1f ms",
                         (time.perf_counter() - t0) * 1000)

        elif mode == CorrectionMode.AUTO_LEVEL_CONTRAST:
            t0 = time.perf_counter()
            image = effects.auto_level(image)
            image = effects.auto_contrast(image)
            logger.debug("[process] auto_level+contrast %.1f ms",
                         (time.perf_counter() - t0) * 1000)

        elif mode == CorrectionMode.RECIPE:
            t0 = time.perf_counter()
            from myphotoworks.recipes.builtin_recipes import BUILTIN_RECIPES
            from myphotoworks.recipes.recipe_processor import apply_recipe
            recipe = BUILTIN_RECIPES.get(settings.recipe_name)
            if recipe is not None:
                image = apply_recipe(image, recipe)
            logger.debug("[process] recipe(%s) %.1f ms",
                         settings.recipe_name, (time.perf_counter() - t0) * 1000)

        if settings.brightness != 0 or settings.contrast != 0:
            t0 = time.perf_counter()
            image = effects.apply_brightness_contrast(
                image, settings.brightness, settings.contrast
            )
            logger.debug("[process] brightness/contrast %.1f ms",
                         (time.perf_counter() - t0) * 1000)

    if settings.resize_enabled and settings.resize_px > 0:
        t0 = time.perf_counter()
        image = resize_by_axis(image, settings.resize_axis, settings.resize_px)
        logger.debug("[process] resize %.1f ms",
                     (time.perf_counter() - t0) * 1000)

    logger.debug("[process] TOTAL %.1f ms  (%s)",
                 (time.perf_counter() - t_total) * 1000,
                 photo_item.source_path.name)
    return image


# The fields the user can specify: (IFD, tag)
_MAKE = ("0th", piexif.ImageIFD.Make)
_MODEL = ("0th", piexif.ImageIFD.Model)
_SOFTWARE = ("0th", piexif.ImageIFD.Software)
_DATE = ("Exif", piexif.ExifIFD.DateTimeOriginal)


def _is_blank(field: tuple[str, int], raw) -> bool:
    """No usable value: absent, only spaces/NULs, or a date of zeros ("0000:00:00 00:00:00")."""
    if not isinstance(raw, bytes):
        return raw is None
    return not raw.strip(b" \x00:0" if field == _DATE else b" \x00")


def _fill_exif(exif: dict, settings: AppSettings) -> None:
    """Write the user-specified fields into *exif* (a piexif dict) following exif_fill_mode."""
    if settings.exif_fill_mode == ExifFillMode.OFF:
        return
    date = datetime.now() if settings.exif_date_now else settings.exif_date
    # not strftime: %Y is not zero-padded on every platform
    date_text = date.isoformat(" ", "seconds").replace("-", ":") if date else ""
    for field, enabled, text in (
        (_MAKE, settings.exif_make_enabled, settings.exif_make),
        (_MODEL, settings.exif_model_enabled, settings.exif_model),
        (_SOFTWARE, settings.exif_software_enabled, settings.exif_software),
        (_DATE, settings.exif_date_enabled, date_text),
    ):
        ifd_name, tag = field
        ifd = exif.setdefault(ifd_name, {})
        if not enabled or not text.strip():
            continue
        if settings.exif_fill_mode == ExifFillMode.MISSING and not _is_blank(field, ifd.get(tag)):
            continue
        ifd[tag] = text.strip().encode("utf-8")
        if field == _DATE:
            # these refine the time that was just replaced
            ifd.pop(piexif.ExifIFD.SubSecTimeOriginal, None)
            ifd.pop(piexif.ExifIFD.OffsetTimeOriginal, None)


def _embedded_exif(path: Path) -> dict:
    """EXIF of a format piexif cannot open (PNG), through Pillow; {} if there is none."""
    try:
        with Image.open(path) as img:
            return piexif.load(img.info["exif"])
    except Exception:
        return {}


_MAX_EXIF_BYTES = 65533    # a JPEG holds EXIF in one segment with a 2-byte length


def _dump_within_limit(exif: dict) -> bytes:
    """piexif.dump, dropping the largest values until the block fits a JPEG (a TIFF may carry
    big XMP / Photoshop data among its ordinary tags)."""
    data = piexif.dump(exif)
    while len(data) > _MAX_EXIF_BYTES:
        size, ifd_name, tag = max(
            (len(value), ifd_name, tag)
            for ifd_name in ("0th", "Exif")
            for tag, value in exif[ifd_name].items()
            if isinstance(value, (bytes, tuple))
        )
        logger.warning("[save] EXIF too long for JPEG: dropped tag %d (%d bytes)", tag, size)
        del exif[ifd_name][tag]
        data = piexif.dump(exif)
    return data


def _output_exif(image: Image.Image, settings: AppSettings, source_path: Path) -> bytes | None:
    """EXIF block for the saved file: the source's, corrected and filled; None = no EXIF."""
    fill = settings.exif_fill_mode != ExifFillMode.OFF
    try:
        exif = piexif.load(str(source_path))
    except Exception:          # unreadable, or a format piexif does not know (PNG, BMP)
        if not fill:
            return None
        exif = _embedded_exif(source_path)
    # Pixels are already rotated by exif_transpose; reset Orientation to Normal
    # so viewers don't rotate again.
    exif.setdefault("0th", {})[piexif.ImageIFD.Orientation] = 1
    # The pixels may be turned or resized: keep the size tags true and drop the
    # source's embedded thumbnail (it would show the old framing / orientation).
    exif_ifd = exif.setdefault("Exif", {})
    if (piexif.ExifIFD.PixelXDimension in exif_ifd
            or piexif.ExifIFD.PixelYDimension in exif_ifd):
        exif_ifd[piexif.ExifIFD.PixelXDimension] = image.width
        exif_ifd[piexif.ExifIFD.PixelYDimension] = image.height
    exif["1st"] = {}
    exif["thumbnail"] = None
    _fill_exif(exif, settings)
    try:
        return _dump_within_limit(exif)
    except Exception:          # some source tag cannot be written back
        if not fill:
            return None
    # Keep at least the fields this feature is about.
    minimal: dict = {"0th": {piexif.ImageIFD.Orientation: 1}, "Exif": {}}
    for ifd_name, tag in (_MAKE, _MODEL, _SOFTWARE, _DATE):
        raw = exif[ifd_name].get(tag)
        if isinstance(raw, bytes):
            minimal[ifd_name][tag] = raw
    return piexif.dump(minimal)


def save(
    image: Image.Image,
    output_path: Path,
    settings: AppSettings,
    source_path: Path | None = None,
) -> None:
    """Save the processed image as JPEG, preserving EXIF from source and adding the fields the
    user specified (settings.exif_*)."""
    kwargs: dict = {
        "quality": settings.output_quality,
        "subsampling": 0,
    }

    if source_path is not None:
        exif_bytes = _output_exif(image, settings, source_path)
        if exif_bytes is not None:
            kwargs["exif"] = exif_bytes

    image.save(output_path, format="JPEG", **kwargs)
