"""Writing user-specified EXIF (model, maker, software, date taken) into saved photos.

``AppSettings.exif_fill_mode`` is OFF, FORCE (overwrite) or MISSING (fill only the fields the
source leaves empty, decided per field). Each field has its own ``*_enabled`` check box.
"""
import os
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import piexif  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from myphotoworks.models.photo_item import PhotoItem  # noqa: E402
from myphotoworks.models.settings import AppSettings  # noqa: E402
from myphotoworks.processing import processor  # noqa: E402
from myphotoworks.utils.config import load_settings, save_settings  # noqa: E402

FIXED = datetime(2001, 2, 3, 4, 5, 6)
FIXED_TEXT = "2001:02:03 04:05:06"


def fill_settings(mode: str, **changes) -> AppSettings:
    """All four fields checked, with a fixed date, unless *changes* says otherwise."""
    from myphotoworks.models.settings import ExifFillMode

    values = dict(
        exif_fill_mode=ExifFillMode(mode),
        exif_model_enabled=True, exif_model="M6",
        exif_make_enabled=True, exif_make="Leica",
        exif_software_enabled=True, exif_software="myPhotoWorks",
        exif_date_enabled=True, exif_date_now=False, exif_date=FIXED,
    )
    return AppSettings(**(values | changes))


def make_source(tmp_path, zeroth=None, exif=None, name="src.jpg"):
    path = tmp_path / name
    image = Image.new("RGB", (60, 40), (120, 100, 80))
    if zeroth is None and exif is None:
        image.save(path)
    else:
        image.save(path, exif=piexif.dump({"0th": zeroth or {}, "Exif": exif or {}}))
    return path


def saved_tags(tmp_path, source, settings) -> dict:
    """Save *source* with *settings*; return the four fields of the output (None = no tag)."""
    out = tmp_path / "out.jpg"
    processor.save(Image.new("RGB", (60, 40)), out, settings, source_path=source)
    data = piexif.load(str(out))

    def text(ifd, tag):
        raw = data[ifd].get(tag)
        return None if raw is None else raw.decode("utf-8")

    return {
        "make": text("0th", piexif.ImageIFD.Make),
        "model": text("0th", piexif.ImageIFD.Model),
        "software": text("0th", piexif.ImageIFD.Software),
        "date": text("Exif", piexif.ExifIFD.DateTimeOriginal),
    }


FILLED = {"make": "Leica", "model": "M6", "software": "myPhotoWorks", "date": FIXED_TEXT}
SOURCE_0TH = {piexif.ImageIFD.Make: b"FUJIFILM", piexif.ImageIFD.Model: b"X-T5",
              piexif.ImageIFD.Software: b"Firmware 1.0"}
SOURCE_EXIF = {piexif.ExifIFD.DateTimeOriginal: b"2020:01:01 10:00:00"}
SOURCE = {"make": "FUJIFILM", "model": "X-T5", "software": "Firmware 1.0",
          "date": "2020:01:01 10:00:00"}


# ---- saving ---------------------------------------------------------------------------------


def test_off_writes_nothing(tmp_path):
    tags = saved_tags(tmp_path, make_source(tmp_path), fill_settings("off"))
    assert tags == dict.fromkeys(FILLED)


def test_force_overwrites_existing_values(tmp_path):
    src = make_source(tmp_path, SOURCE_0TH, SOURCE_EXIF)
    assert saved_tags(tmp_path, src, fill_settings("force")) == FILLED


def test_missing_keeps_existing_values(tmp_path):
    src = make_source(tmp_path, SOURCE_0TH, SOURCE_EXIF)
    assert saved_tags(tmp_path, src, fill_settings("missing")) == SOURCE


def test_missing_is_decided_per_field(tmp_path):
    """A scanner that wrote only its software: that stays, the other three are filled."""
    src = make_source(tmp_path, {piexif.ImageIFD.Software: b"VueScan"})
    assert saved_tags(tmp_path, src, fill_settings("missing")) == FILLED | {"software": "VueScan"}


def test_missing_treats_blank_values_as_missing(tmp_path):
    src = make_source(
        tmp_path,
        {piexif.ImageIFD.Make: b"   ", piexif.ImageIFD.Model: b"\x00\x00"},
        {piexif.ExifIFD.DateTimeOriginal: b"0000:00:00 00:00:00"},
    )
    assert saved_tags(tmp_path, src, fill_settings("missing")) == FILLED


@pytest.mark.parametrize("mode", ["force", "missing"])
@pytest.mark.parametrize("name", ["src.jpg", "src.png", "src.bmp"])
def test_source_without_exif_is_filled(tmp_path, mode, name):
    """piexif cannot read PNG/BMP at all; those files still get the values."""
    src = make_source(tmp_path, name=name)
    assert saved_tags(tmp_path, src, fill_settings(mode)) == FILLED


@pytest.mark.parametrize("field", ["make", "model", "software", "date"])
def test_unchecked_field_is_left_alone(tmp_path, field):
    src = make_source(tmp_path, SOURCE_0TH, SOURCE_EXIF)
    settings = fill_settings("force", **{f"exif_{field}_enabled": False})
    assert saved_tags(tmp_path, src, settings) == FILLED | {field: SOURCE[field]}


def test_checked_but_empty_text_does_not_erase(tmp_path):
    src = make_source(tmp_path, SOURCE_0TH, SOURCE_EXIF)
    tags = saved_tags(tmp_path, src, fill_settings("force", exif_model="  "))
    assert tags == FILLED | {"model": "X-T5"}


def test_korean_text_round_trips(tmp_path):
    tags = saved_tags(tmp_path, make_source(tmp_path), fill_settings("force", exif_model="필름"))
    assert tags["model"] == "필름"


def test_other_tags_survive_and_orientation_is_normal(tmp_path):
    src = make_source(tmp_path, {piexif.ImageIFD.Orientation: 6},
                      {piexif.ExifIFD.ISOSpeedRatings: 400})
    saved_tags(tmp_path, src, fill_settings("force"))
    data = piexif.load(str(tmp_path / "out.jpg"))
    assert data["Exif"][piexif.ExifIFD.ISOSpeedRatings] == 400
    assert data["0th"][piexif.ImageIFD.Orientation] == 1


def test_new_date_drops_the_old_subsecond_and_offset(tmp_path):
    """They belong to the replaced time and would shift the new one."""
    src = make_source(tmp_path, {}, SOURCE_EXIF | {
        piexif.ExifIFD.SubSecTimeOriginal: b"77", piexif.ExifIFD.OffsetTimeOriginal: b"+09:00"})
    saved_tags(tmp_path, src, fill_settings("force"))
    exif = piexif.load(str(tmp_path / "out.jpg"))["Exif"]
    assert piexif.ExifIFD.SubSecTimeOriginal not in exif
    assert piexif.ExifIFD.OffsetTimeOriginal not in exif


def test_current_time_is_the_moment_of_saving(tmp_path):
    settings = fill_settings("force", exif_date_now=True)     # the fixed date is ignored
    before = datetime.now().replace(microsecond=0)
    tags = saved_tags(tmp_path, make_source(tmp_path), settings)
    assert before <= datetime.strptime(tags["date"], "%Y:%m:%d %H:%M:%S") <= datetime.now()


def test_unwritable_source_tag_does_not_lose_the_values(tmp_path, monkeypatch):
    """piexif can read some tags it cannot dump; the four fields are then saved without them."""
    src = make_source(tmp_path, {piexif.ImageIFD.Software: b"VueScan"})
    real_load = piexif.load

    def load_with_bad_tag(path):
        data = real_load(path)
        if path == str(src):
            data["Exif"][piexif.ExifIFD.SceneType] = 1      # must be bytes: dump() raises
        return data

    monkeypatch.setattr(piexif, "load", load_with_bad_tag)
    assert saved_tags(tmp_path, src, fill_settings("missing")) == FILLED | {"software": "VueScan"}


def test_missing_keeps_the_exif_of_a_png(tmp_path):
    """piexif cannot open a PNG, but the PNG may still carry EXIF."""
    src = make_source(tmp_path, SOURCE_0TH, SOURCE_EXIF, name="src.png")
    assert saved_tags(tmp_path, src, fill_settings("missing")) == SOURCE


XMP_TAG = 700


def make_tiff(tmp_path, xmp_size):
    """A TIFF keeps XMP among its ordinary tags, with no size limit."""
    from PIL.TiffImagePlugin import ImageFileDirectory_v2

    info = ImageFileDirectory_v2()
    info[piexif.ImageIFD.Make] = "FUJIFILM"
    info.tagtype[XMP_TAG] = 1      # BYTE
    info[XMP_TAG] = b"x" * xmp_size
    path = tmp_path / "src.tif"
    Image.new("RGB", (60, 40)).save(path, tiffinfo=info)
    return path


@pytest.mark.parametrize("mode, model, make", [
    ("off", None, "FUJIFILM"), ("force", "M6", "Leica"), ("missing", "M6", "FUJIFILM")])
def test_oversized_metadata_loses_only_the_big_tag(tmp_path, mode, model, make):
    """A JPEG holds at most 64 KB of EXIF; the photo must be saved anyway."""
    tags = saved_tags(tmp_path, make_tiff(tmp_path, 70_000), fill_settings(mode))
    assert tags["model"] == model and tags["make"] == make
    assert XMP_TAG not in piexif.load(str(tmp_path / "out.jpg"))["0th"]


def test_metadata_within_the_limit_is_kept(tmp_path):
    saved_tags(tmp_path, make_tiff(tmp_path, 60_000), fill_settings("off"))
    assert len(piexif.load(str(tmp_path / "out.jpg"))["0th"][XMP_TAG]) == 60_000


def test_batch_save_writes_the_values(qtbot, tmp_path):
    from myphotoworks.workers.batch_worker import BatchWorker

    src = make_source(tmp_path)
    BatchWorker([PhotoItem(source_path=src)], fill_settings("missing")).run()
    data = piexif.load(str(tmp_path / "output" / "src.jpg"))
    assert data["0th"][piexif.ImageIFD.Model] == b"M6"


def test_batch_is_not_affected_by_edits_after_it_started(qtbot, tmp_path):
    """The settings panel changes its settings in place on every keystroke."""
    from myphotoworks.workers.batch_worker import BatchWorker

    settings = fill_settings("force")
    worker = BatchWorker([PhotoItem(source_path=make_source(tmp_path))], settings)
    settings.exif_model = "Ni"
    worker.run()
    data = piexif.load(str(tmp_path / "output" / "src.jpg"))
    assert data["0th"][piexif.ImageIFD.Model] == b"M6"


def test_preview_panes_carry_the_values():
    from myphotoworks.ui.preview_window import initial_pane_settings

    base = fill_settings("force")
    for pane in range(3):
        settings = initial_pane_settings(base, pane)
        assert settings.exif_fill_mode == base.exif_fill_mode
        assert settings.exif_model == "M6" and settings.exif_date == FIXED


# ---- settings -------------------------------------------------------------------------------


def test_defaults_are_off_and_unchecked():
    from myphotoworks.models.settings import ExifFillMode

    s = AppSettings()
    assert s.exif_fill_mode == ExifFillMode.OFF
    assert not (s.exif_model_enabled or s.exif_make_enabled
                or s.exif_software_enabled or s.exif_date_enabled)
    assert s.exif_date_now is True and s.exif_date is None


@pytest.mark.parametrize("mode", ["off", "force", "missing"])
def test_config_round_trip(mode):
    import json

    cfg = {}
    original = fill_settings(mode)
    save_settings(cfg, original)
    assert load_settings(json.loads(json.dumps(cfg))) == original


def test_bad_date_in_config_keeps_the_other_settings():
    cfg = {}
    save_settings(cfg, fill_settings("force", output_quality=75))
    cfg["app_settings"]["exif_date"] = "not a date"
    restored = load_settings(cfg)
    assert restored.exif_date is None
    assert restored.output_quality == 75 and restored.exif_model == "M6"


def test_unusable_fixed_date_falls_back_to_current_time():
    """Otherwise the tab shows a date that is never written."""
    cfg = {}
    save_settings(cfg, fill_settings("force"))
    cfg["app_settings"]["exif_date"] = None
    assert load_settings(cfg).exif_date_now is True


# ---- output tab -----------------------------------------------------------------------------


@pytest.fixture
def make_panel(qtbot):
    from myphotoworks.ui.settings_panel import SettingsPanel

    def make(settings=None):
        panel = SettingsPanel(settings or AppSettings())
        qtbot.addWidget(panel)
        return panel

    return make


def test_section_is_below_jpg_quality(make_panel):
    from myphotoworks.ui.section import Section

    panel = make_panel()
    titles = [s.title() for s in panel.widget(2).findChildren(Section)]
    assert titles[-2:] == ["JPG 품질", "EXIF 입력"]


def test_output_tab_scrolls(make_panel):
    """The taller tab must not raise the minimum height of the main window."""
    from PyQt6.QtWidgets import QScrollArea

    panel = make_panel()
    assert isinstance(panel.widget(2), QScrollArea)


def test_three_modes_are_offered(make_panel):
    panel = make_panel()
    combo = panel._exif_mode_combo
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Off", "강제 지정", "EXIF 정보가 없는 경우에만 지정"]


def test_inputs_follow_mode_and_check_box(make_panel):
    panel = make_panel()
    assert not panel._exif_model_cb.isEnabled() and not panel._exif_model_edit.isEnabled()
    panel._exif_mode_combo.setCurrentIndex(1)
    assert panel._exif_model_cb.isEnabled() and not panel._exif_model_edit.isEnabled()
    panel._exif_model_cb.setChecked(True)
    assert panel._exif_model_edit.isEnabled()


def test_date_input_is_disabled_while_current_time_is_on(make_panel):
    panel = make_panel(fill_settings("force", exif_date_now=True))
    assert panel._exif_now_cb.isEnabled() and not panel._exif_date_edit.isEnabled()
    panel._exif_now_cb.setChecked(False)
    assert panel._exif_date_edit.isEnabled()


def test_turning_current_time_off_stores_the_displayed_date(make_panel):
    """The shown date is what gets saved even if the user never edits it."""
    panel = make_panel(fill_settings("force", exif_date_now=True, exif_date=None))
    panel._exif_now_cb.setChecked(False)
    assert panel.settings().exif_date is not None
    assert panel.settings().exif_date == panel._exif_date_edit.dateTime().toPyDateTime()


def test_edits_reach_settings_and_emit(make_panel, qtbot):
    from PyQt6.QtCore import QDateTime

    panel = make_panel(fill_settings("force"))
    with qtbot.waitSignal(panel.settings_changed):
        panel._exif_make_edit.setText("Nikon")
    with qtbot.waitSignal(panel.settings_changed):
        panel._exif_software_cb.setChecked(False)
    with qtbot.waitSignal(panel.settings_changed):
        panel._exif_date_edit.setDateTime(QDateTime(1999, 12, 31, 23, 59, 58))
    s = panel.settings()
    assert s.exif_make == "Nikon" and s.exif_software_enabled is False
    assert s.exif_date == datetime(1999, 12, 31, 23, 59, 58)


def test_load_settings_refreshes_widgets_without_changing_values(make_panel):
    panel = make_panel()
    settings = fill_settings("missing")
    panel.load_settings(settings)
    assert panel.settings() == settings
    assert panel._exif_mode_combo.currentIndex() == 2
    assert panel._exif_model_edit.text() == "M6"
    assert panel._exif_date_edit.dateTime().toPyDateTime() == FIXED


@pytest.mark.parametrize("name", ["_exif_mode_combo", "_exif_date_edit",
                                  "_quality_slider", "_quality_spin"])
def test_wheel_over_an_unfocused_input_does_not_change_it(make_panel, name):
    import copy

    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QApplication

    panel = make_panel(fill_settings("force"))
    before = copy.copy(panel.settings())
    for delta in (120, -120, -120):
        QApplication.sendEvent(getattr(panel, name), QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, delta),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
    assert panel.settings() == before
