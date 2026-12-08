"""Persistent user configuration (last-used paths, window geometry, settings)."""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from myphotoworks.core.grouping import GroupingMode
from myphotoworks.core.ranking import SENSITIVITY_CHOICES
from myphotoworks.models.settings import (
    AppSettings,
    CorrectionMode,
    ExifFillMode,
    OutputPathMode,
    ResizeAxis,
)

_CONFIG_PATH = Path.home() / ".myphotoworks" / "config.json"
_SETTINGS_KEY = "app_settings"
# v2: EXIF hint option became default-on; older configs stored the old default (False).
_GROUPING_UI_VERSION = 2
_DEFAULT_SENSITIVITY = 1.0


def load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(data: dict) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _CONFIG_PATH.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def save_settings(cfg: dict, settings: AppSettings) -> None:
    """Serialize AppSettings into cfg dict (call save_config afterwards)."""
    cfg[_SETTINGS_KEY] = {
        "correction_mode": settings.correction_mode.value,
        "recipe_name": settings.recipe_name,
        "brightness": settings.brightness,
        "contrast": settings.contrast,
        "resize_enabled": settings.resize_enabled,
        "resize_axis": settings.resize_axis.value,
        "resize_px": settings.resize_px,
        "output_path_mode": settings.output_path_mode.value,
        "output_custom_dir": str(settings.output_custom_dir),
        "output_prefix": settings.output_prefix,
        "output_suffix": settings.output_suffix,
        "output_quality": settings.output_quality,
        "exif_fill_mode": settings.exif_fill_mode.value,
        "exif_model_enabled": settings.exif_model_enabled,
        "exif_model": settings.exif_model,
        "exif_make_enabled": settings.exif_make_enabled,
        "exif_make": settings.exif_make,
        "exif_software_enabled": settings.exif_software_enabled,
        "exif_software": settings.exif_software,
        "exif_date_enabled": settings.exif_date_enabled,
        "exif_date_now": settings.exif_date_now,
        "exif_date": settings.exif_date.isoformat() if settings.exif_date else None,
        "grouping_mode": settings.grouping_mode.value,
        "similarity_slider": settings.similarity_slider,
        "time_gap": settings.time_gap,
        "global_clustering": settings.global_clustering,
        "use_exif_hints": settings.use_exif_hints,
        "recommend_sensitivity": settings.recommend_sensitivity,
        "show_reason": settings.show_reason,
        "selection_log": settings.selection_log,
        "grouping_ui_version": _GROUPING_UI_VERSION,
    }


def _sensitivity(value) -> float:
    """Deadband multiplier from a config value, snapped to the nearest settings step so the UI
    and the recommendation always agree; anything unusable means "normal" (1.0).

    Old configs also carried ``weight_*`` and ``show_score`` keys; they are simply not read.
    """
    try:
        v = float(value)
    except (TypeError, ValueError):
        return _DEFAULT_SENSITIVITY
    if not (math.isfinite(v) and v > 0.0):
        return _DEFAULT_SENSITIVITY
    return min((scale for scale, _name in SENSITIVITY_CHOICES), key=lambda s: abs(s - v))


def _date(value) -> datetime | None:
    """Date from a config value; an unusable one must not reset the other settings."""
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def load_settings(cfg: dict) -> AppSettings:
    """Deserialize AppSettings from cfg dict. Returns defaults on any error."""
    data = cfg.get(_SETTINGS_KEY)
    if not data:
        return AppSettings()
    try:
        # Backward compat: old configs may have auto_level/auto_contrast bools
        correction_mode_str = data.get("correction_mode")
        if correction_mode_str is None:
            old_al = bool(data.get("auto_level", False))
            old_ac = bool(data.get("auto_contrast", False))
            if old_al and old_ac:
                correction_mode_str = CorrectionMode.AUTO_LEVEL_CONTRAST.value
            elif old_al:
                correction_mode_str = CorrectionMode.AUTO_LEVEL.value
            elif old_ac:
                correction_mode_str = CorrectionMode.AUTO_CONTRAST.value
            else:
                correction_mode_str = CorrectionMode.NONE.value

        exif_date = _date(data.get("exif_date"))
        return AppSettings(
            correction_mode=CorrectionMode(correction_mode_str),
            recipe_name=str(data.get("recipe_name", "")),
            brightness=int(data.get("brightness", 0)),
            contrast=int(data.get("contrast", 0)),
            resize_enabled=bool(data.get("resize_enabled", False)),
            resize_axis=ResizeAxis(data.get("resize_axis", ResizeAxis.LONG.value)),
            resize_px=int(data.get("resize_px", 1920)),
            output_path_mode=OutputPathMode(
                data.get("output_path_mode", OutputPathMode.FIRST_FILE.value)
            ),
            output_custom_dir=Path(data.get("output_custom_dir", ".")),
            output_prefix=str(data.get("output_prefix", "")),
            output_suffix=str(data.get("output_suffix", "")),
            output_quality=int(data.get("output_quality", 90)),
            exif_fill_mode=ExifFillMode(data.get("exif_fill_mode", ExifFillMode.OFF.value)),
            exif_model_enabled=bool(data.get("exif_model_enabled", False)),
            exif_model=str(data.get("exif_model", "")),
            exif_make_enabled=bool(data.get("exif_make_enabled", False)),
            exif_make=str(data.get("exif_make", "")),
            exif_software_enabled=bool(data.get("exif_software_enabled", False)),
            exif_software=str(data.get("exif_software", "")),
            exif_date_enabled=bool(data.get("exif_date_enabled", False)),
            # without a usable date only "current time" can be written
            exif_date_now=bool(data.get("exif_date_now", True)) or exif_date is None,
            exif_date=exif_date,
            grouping_mode=GroupingMode(data.get("grouping_mode", GroupingMode.AUTO.value)),
            similarity_slider=int(data.get("similarity_slider", 50)),
            time_gap=float(data.get("time_gap", 2.0)),
            global_clustering=bool(data.get("global_clustering", False)),
            use_exif_hints=(
                True if int(data.get("grouping_ui_version", 1)) < _GROUPING_UI_VERSION
                else bool(data.get("use_exif_hints", True))
            ),
            recommend_sensitivity=_sensitivity(data.get("recommend_sensitivity")),
            show_reason=bool(data.get("show_reason", True)),
            selection_log=bool(data.get("selection_log", True)),
        )
    except Exception:
        return AppSettings()
