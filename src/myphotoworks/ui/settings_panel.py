"""SettingsPanel — 보정 / 리사이즈 / 출력 / 그룹 4탭."""
from __future__ import annotations

import copy
from pathlib import Path

from PyQt6.QtCore import QDateTime, QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from myphotoworks.models.settings import (
    AppSettings,
    CorrectionMode,
    ExifFillMode,
    OutputPathMode,
    ResizeAxis,
)
from myphotoworks.recipes.builtin_recipes import (
    BUILTIN_RECIPES,
    build_correction_combo_items,
    populate_correction_combo,
)
from myphotoworks.ui.section import HEADER_H, Section
from myphotoworks.ui.styles import tokens

RESIZE_PRESETS = [1080, 1920, 2048, 2560, 3840]

EXIF_MODES = [
    ("Off", ExifFillMode.OFF),
    ("강제 지정", ExifFillMode.FORCE),
    ("EXIF 정보가 없는 경우에만 지정", ExifFillMode.MISSING),
]

# Maps combo index → (CorrectionMode, recipe_key) for SettingsPanel / _EffectsBar
_COMBO_ITEMS = build_correction_combo_items()


class SettingsPanel(QTabWidget):
    """Tab widget owning AppSettings.

    Signal
    ------
    settings_changed(AppSettings)  — emitted on any change.
    """

    settings_changed = pyqtSignal(object)
    sensitivity_changed = pyqtSignal()
    display_changed = pyqtSignal()
    group_run_requested = pyqtSignal()
    group_cancel_requested = pyqtSignal()
    group_review_requested = pyqtSignal()
    group_rescore_requested = pyqtSignal()
    group_export_labels_requested = pyqtSignal()

    def __init__(self, settings: AppSettings, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.addTab(self._build_effects_tab(), "보정")
        self.addTab(self._build_resize_tab(), "리사이즈")
        self.addTab(self._build_output_tab(), "출력")
        self._build_group_tab()
        # section content sits under its header band, indented so the grouping reads
        for box in self.findChildren(Section):
            box.layout().setContentsMargins(12, HEADER_H + 10, 4, 14)

    def settings(self) -> AppSettings:
        return self._settings

    def load_settings(self, settings: AppSettings) -> None:
        """Replace current settings and refresh all widgets."""
        self._settings = copy.copy(settings)
        self._refresh_effects()
        self._refresh_resize()
        self._refresh_output()
        self.group_tab.set_settings(self._settings)

    # ------------------------------------------------------------------
    # 그룹 탭
    # ------------------------------------------------------------------

    def _build_group_tab(self) -> None:
        from myphotoworks.ui.group_tab import GroupTab

        self.group_tab = GroupTab(self._settings)
        self.group_tab.changed.connect(self._emit)
        self.group_tab.sensitivity_changed.connect(self.sensitivity_changed)
        self.group_tab.display_changed.connect(self.display_changed)
        self.group_tab.run_requested.connect(self.group_run_requested)
        self.group_tab.cancel_requested.connect(self.group_cancel_requested)
        self.group_tab.review_requested.connect(self.group_review_requested)
        self.group_tab.rescore_requested.connect(self.group_rescore_requested)
        self.group_tab.export_labels_requested.connect(self.group_export_labels_requested)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        # always shown: expanding "추천 민감도 (고급)" must not narrow the content mid-click
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        scroll.setObjectName("groupScroll")  # styled in light_table.qss
        scroll.setWidget(self.group_tab)
        self.addTab(scroll, "그룹")

    # ------------------------------------------------------------------
    # 보정 탭
    # ------------------------------------------------------------------

    def _build_effects_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 8, 14, 12)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Correction mode dropdown
        mode_group = Section("보정 방식")
        mode_layout = QVBoxLayout(mode_group)
        self._mode_combo = QComboBox()
        populate_correction_combo(self._mode_combo)
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_layout.addWidget(self._mode_combo)
        layout.addWidget(mode_group)

        # Brightness / Contrast
        bc_group = Section("밝기 / 대비")
        bc_layout = QFormLayout(bc_group)

        self._brightness_slider = _LabeledSlider(-100, 100, self._settings.brightness)
        self._brightness_slider.valueChanged.connect(self._on_brightness)
        bc_layout.addRow("밝기", self._brightness_slider)

        self._contrast_slider = _LabeledSlider(-100, 100, self._settings.contrast)
        self._contrast_slider.valueChanged.connect(self._on_contrast)
        bc_layout.addRow("대비", self._contrast_slider)

        layout.addWidget(bc_group)

        # Recipe info (shown only when RECIPE mode is selected)
        self._recipe_info_group = Section("레시피 정보")
        self._recipe_info_layout = QFormLayout(self._recipe_info_group)
        self._recipe_info_labels: dict[str, QLabel] = {}
        recipe_fields = ("필름 시뮬레이션", "화이트밸런스", "톤 커브", "채도", "선명도", "그레인")
        for field_name in recipe_fields:
            lbl = QLabel("—")
            lbl.setWordWrap(True)
            self._recipe_info_layout.addRow(field_name, lbl)
            self._recipe_info_labels[field_name] = lbl
        layout.addWidget(self._recipe_info_group)

        self._sync_mode_combo()
        self._update_recipe_info()
        return tab

    def _refresh_effects(self) -> None:
        self._sync_mode_combo()
        self._brightness_slider.setValue(self._settings.brightness)
        self._contrast_slider.setValue(self._settings.contrast)
        self._update_recipe_info()

    def _sync_mode_combo(self) -> None:
        """Set combo selection to match current settings without firing signals."""
        target_mode = self._settings.correction_mode
        target_key = self._settings.recipe_name

        self._mode_combo.blockSignals(True)
        for i, item in enumerate(_COMBO_ITEMS):
            if item.is_separator:
                continue
            if item.mode == target_mode and item.recipe_key == target_key:
                # Find actual combo index (separators occupy an index too)
                self._mode_combo.setCurrentIndex(i)
                break
        self._mode_combo.blockSignals(False)

    def _update_recipe_info(self) -> None:
        """Show or hide the recipe info group based on current mode."""
        is_recipe = self._settings.correction_mode == CorrectionMode.RECIPE
        self._recipe_info_group.setVisible(is_recipe)
        if not is_recipe:
            return

        rd = BUILTIN_RECIPES.get(self._settings.recipe_name)
        if rd is None:
            return

        self._recipe_info_labels["필름 시뮬레이션"].setText(rd.film_sim.value)
        self._recipe_info_labels["화이트밸런스"].setText(
            f"{rd.wb_kelvin}K  R:{rd.wb_shift_r:+d}  B:{rd.wb_shift_b:+d}"
        )
        self._recipe_info_labels["톤 커브"].setText(
            f"S:{rd.tone_shadow:+d}  H:{rd.tone_highlight:+d}"
        )
        self._recipe_info_labels["채도"].setText(f"{rd.color:+d}")
        self._recipe_info_labels["선명도"].setText(f"{rd.sharpness:+d}")
        self._recipe_info_labels["그레인"].setText(rd.grain_effect)

    # ------------------------------------------------------------------
    # 리사이즈 탭
    # ------------------------------------------------------------------

    def _build_resize_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 8, 14, 12)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        resize_group = Section("리사이즈 설정")
        form = QFormLayout(resize_group)

        self._resize_cb = QCheckBox("리사이즈 적용")
        self._resize_cb.setChecked(self._settings.resize_enabled)
        self._resize_cb.toggled.connect(self._on_resize_toggled)
        form.addRow(self._resize_cb)

        self._axis_combo = QComboBox()
        self._axis_combo.addItem("긴 축", ResizeAxis.LONG)
        self._axis_combo.addItem("짧은 축", ResizeAxis.SHORT)
        idx = 0 if self._settings.resize_axis == ResizeAxis.LONG else 1
        self._axis_combo.setCurrentIndex(idx)
        self._axis_combo.currentIndexChanged.connect(self._on_axis_changed)
        form.addRow("기준 축", self._axis_combo)

        px_row = QHBoxLayout()
        self._px_spin = QSpinBox()
        self._px_spin.setRange(1, 99999)
        self._px_spin.setValue(self._settings.resize_px)
        self._px_spin.setSuffix(" px")
        self._px_spin.setGroupSeparatorShown(True)
        self._px_spin.valueChanged.connect(self._on_px_changed)
        px_row.addWidget(self._px_spin)

        self._preset_combo = QComboBox()
        self._preset_combo.addItem("프리셋")
        for p in RESIZE_PRESETS:
            self._preset_combo.addItem(f"{p:,}")
        self._preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        px_row.addWidget(self._preset_combo)

        form.addRow("픽셀값", px_row)
        layout.addWidget(resize_group)

        self._update_resize_controls()
        return tab

    def _refresh_resize(self) -> None:
        self._resize_cb.setChecked(self._settings.resize_enabled)
        idx = 0 if self._settings.resize_axis == ResizeAxis.LONG else 1
        self._axis_combo.setCurrentIndex(idx)
        self._px_spin.setValue(self._settings.resize_px)
        self._update_resize_controls()

    def _update_resize_controls(self) -> None:
        enabled = self._settings.resize_enabled
        self._axis_combo.setEnabled(enabled)
        self._px_spin.setEnabled(enabled)
        self._preset_combo.setEnabled(enabled)

    # ------------------------------------------------------------------
    # 출력 탭
    # ------------------------------------------------------------------

    def _build_output_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(14, 8, 14, 12)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        path_group = Section("저장 경로")
        path_layout = QVBoxLayout(path_group)

        self._radio_first = QRadioButton("첫 번째 파일 기준 output 폴더")
        self._radio_per = QRadioButton("각 파일별 output 폴더")
        self._radio_custom = QRadioButton("직접 지정")

        mode = self._settings.output_path_mode
        self._radio_first.setChecked(mode == OutputPathMode.FIRST_FILE)
        self._radio_per.setChecked(mode == OutputPathMode.PER_FILE)
        self._radio_custom.setChecked(mode == OutputPathMode.CUSTOM)

        self._radio_first.toggled.connect(self._on_path_mode_changed)
        self._radio_per.toggled.connect(self._on_path_mode_changed)
        self._radio_custom.toggled.connect(self._on_path_mode_changed)

        path_layout.addWidget(self._radio_first)
        path_layout.addWidget(self._radio_per)
        path_layout.addWidget(self._radio_custom)

        custom_row = QHBoxLayout()
        self._custom_dir_edit = QLineEdit(str(self._settings.output_custom_dir))
        self._custom_dir_edit.setReadOnly(True)
        custom_row.addWidget(self._custom_dir_edit)
        browse_btn = QPushButton("...")
        browse_btn.setFixedWidth(30)
        browse_btn.clicked.connect(self._on_browse_custom_dir)
        custom_row.addWidget(browse_btn)
        path_layout.addLayout(custom_row)

        layout.addWidget(path_group)
        self._update_custom_dir_controls()

        name_group = Section("파일명")
        name_form = QFormLayout(name_group)

        self._prefix_edit = QLineEdit(self._settings.output_prefix)
        self._prefix_edit.setPlaceholderText("없음")
        self._prefix_edit.textChanged.connect(self._on_prefix_changed)
        name_form.addRow("Prefix", self._prefix_edit)

        self._suffix_edit = QLineEdit(self._settings.output_suffix)
        self._suffix_edit.setPlaceholderText("없음")
        self._suffix_edit.textChanged.connect(self._on_suffix_changed)
        name_form.addRow("Suffix", self._suffix_edit)

        layout.addWidget(name_group)

        quality_group = Section("JPG 품질")
        quality_layout = QHBoxLayout(quality_group)

        self._quality_slider = QSlider(Qt.Orientation.Horizontal)
        self._quality_slider.setRange(1, 100)
        self._quality_slider.setValue(self._settings.output_quality)
        self._quality_slider.valueChanged.connect(self._on_quality_slider)

        self._quality_spin = QSpinBox()
        self._quality_spin.setRange(1, 100)
        self._quality_spin.setValue(self._settings.output_quality)
        self._quality_spin.setSuffix(" %")
        self._quality_spin.setFixedWidth(tokens.SPIN_WIDTH)
        self._quality_spin.valueChanged.connect(self._on_quality_spin)

        quality_layout.addWidget(self._quality_slider)
        quality_layout.addWidget(self._quality_spin)

        layout.addWidget(quality_group)
        layout.addWidget(self._build_exif_section())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setObjectName("outputScroll")  # styled in light_table.qss
        scroll.setWidget(tab)
        for widget in (self._quality_slider, self._quality_spin,
                       self._exif_mode_combo, self._exif_date_edit):
            widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # the wheel must not give focus
            widget.installEventFilter(self)
        return scroll

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """Scrolling the output tab must not change a value the pointer happens to pass over."""
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            event.ignore()      # goes on to the scroll area
            return True
        return super().eventFilter(obj, event)

    def _build_exif_section(self) -> Section:
        group = Section("EXIF 입력")
        grid = QGridLayout(group)
        grid.setColumnStretch(1, 1)

        self._exif_mode_combo = QComboBox()
        for label, mode in EXIF_MODES:
            self._exif_mode_combo.addItem(label, mode)
        grid.addWidget(self._exif_mode_combo, 0, 0, 1, 2)

        self._exif_model_cb = QCheckBox("카메라 모델")
        self._exif_model_edit = QLineEdit()
        self._exif_make_cb = QCheckBox("카메라 제조자")
        self._exif_make_edit = QLineEdit()
        self._exif_software_cb = QCheckBox("소프트웨어")
        self._exif_software_edit = QLineEdit()
        self._exif_date_cb = QCheckBox("촬영날짜")
        self._exif_date_edit = QDateTimeEdit()
        self._exif_date_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self._exif_date_edit.setCalendarPopup(True)
        self._exif_now_cb = QCheckBox("현재 시간(저장 시점)")
        self._exif_now_cb.setToolTip("파일을 저장하는 순간의 시각을 촬영날짜로 기록합니다.")
        for row, (box, edit) in enumerate((
            (self._exif_model_cb, self._exif_model_edit),
            (self._exif_make_cb, self._exif_make_edit),
            (self._exif_software_cb, self._exif_software_edit),
            (self._exif_date_cb, self._exif_now_cb),
        ), start=1):
            grid.addWidget(box, row, 0)
            grid.addWidget(edit, row, 1)
        # full width: beside a label it would not fit the panel's minimum width
        grid.addWidget(self._exif_date_edit, 5, 0, 1, 2)

        self._refresh_exif()
        self._exif_mode_combo.currentIndexChanged.connect(self._on_exif_changed)
        for box in (self._exif_model_cb, self._exif_make_cb, self._exif_software_cb,
                    self._exif_date_cb, self._exif_now_cb):
            box.toggled.connect(self._on_exif_changed)
        for edit in (self._exif_model_edit, self._exif_make_edit, self._exif_software_edit):
            edit.textChanged.connect(self._on_exif_changed)
        self._exif_date_edit.dateTimeChanged.connect(self._on_exif_changed)
        return group

    def _refresh_exif(self) -> None:
        """Show the settings in the EXIF widgets without firing signals: the slot reads every
        widget, so a half-refreshed form would overwrite the settings."""
        s = self._settings
        date = (QDateTime(s.exif_date) if s.exif_date
                else QDateTime.fromSecsSinceEpoch(QDateTime.currentSecsSinceEpoch()))
        for widget, setter, value in (
            (self._exif_mode_combo, "setCurrentIndex",
             [mode for _label, mode in EXIF_MODES].index(s.exif_fill_mode)),
            (self._exif_model_cb, "setChecked", s.exif_model_enabled),
            (self._exif_model_edit, "setText", s.exif_model),
            (self._exif_make_cb, "setChecked", s.exif_make_enabled),
            (self._exif_make_edit, "setText", s.exif_make),
            (self._exif_software_cb, "setChecked", s.exif_software_enabled),
            (self._exif_software_edit, "setText", s.exif_software),
            (self._exif_date_cb, "setChecked", s.exif_date_enabled),
            (self._exif_now_cb, "setChecked", s.exif_date_now),
            (self._exif_date_edit, "setDateTime", date),
        ):
            widget.blockSignals(True)
            getattr(widget, setter)(value)
            widget.blockSignals(False)
        self._update_exif_controls()

    def _update_exif_controls(self) -> None:
        s = self._settings
        on = s.exif_fill_mode != ExifFillMode.OFF
        for box in (self._exif_model_cb, self._exif_make_cb,
                    self._exif_software_cb, self._exif_date_cb):
            box.setEnabled(on)
        self._exif_model_edit.setEnabled(on and s.exif_model_enabled)
        self._exif_make_edit.setEnabled(on and s.exif_make_enabled)
        self._exif_software_edit.setEnabled(on and s.exif_software_enabled)
        self._exif_now_cb.setEnabled(on and s.exif_date_enabled)
        self._exif_date_edit.setEnabled(on and s.exif_date_enabled and not s.exif_date_now)

    def _refresh_output(self) -> None:
        mode = self._settings.output_path_mode
        self._radio_first.setChecked(mode == OutputPathMode.FIRST_FILE)
        self._radio_per.setChecked(mode == OutputPathMode.PER_FILE)
        self._radio_custom.setChecked(mode == OutputPathMode.CUSTOM)
        self._custom_dir_edit.setText(str(self._settings.output_custom_dir))
        self._prefix_edit.setText(self._settings.output_prefix)
        self._suffix_edit.setText(self._settings.output_suffix)
        self._quality_slider.setValue(self._settings.output_quality)
        self._quality_spin.setValue(self._settings.output_quality)
        self._update_custom_dir_controls()
        self._refresh_exif()

    def _update_custom_dir_controls(self) -> None:
        enabled = self._settings.output_path_mode == OutputPathMode.CUSTOM
        self._custom_dir_edit.setEnabled(enabled)

    # ------------------------------------------------------------------
    # Slots — effects
    # ------------------------------------------------------------------

    def _on_mode_changed(self, index: int) -> None:
        if index < 0 or index >= len(_COMBO_ITEMS):
            return
        item = _COMBO_ITEMS[index]
        if item.is_separator:
            # Prevent selecting a separator — revert to previous valid selection
            self._sync_mode_combo()
            return
        self._settings.correction_mode = item.mode
        self._settings.recipe_name = item.recipe_key
        self._update_recipe_info()
        self._emit()

    def _on_brightness(self, value: int) -> None:
        self._settings.brightness = value
        self._emit()

    def _on_contrast(self, value: int) -> None:
        self._settings.contrast = value
        self._emit()

    # ------------------------------------------------------------------
    # Slots — resize
    # ------------------------------------------------------------------

    def _on_resize_toggled(self, checked: bool) -> None:
        self._settings.resize_enabled = checked
        self._update_resize_controls()
        self._emit()

    def _on_axis_changed(self, index: int) -> None:
        self._settings.resize_axis = self._axis_combo.currentData()
        self._emit()

    def _on_px_changed(self, value: int) -> None:
        self._settings.resize_px = value
        self._emit()

    def _on_preset_selected(self, index: int) -> None:
        if index == 0:
            return
        px = RESIZE_PRESETS[index - 1]
        self._px_spin.setValue(px)
        self._preset_combo.setCurrentIndex(0)

    # ------------------------------------------------------------------
    # Slots — output
    # ------------------------------------------------------------------

    def _on_path_mode_changed(self) -> None:
        if self._radio_first.isChecked():
            self._settings.output_path_mode = OutputPathMode.FIRST_FILE
        elif self._radio_per.isChecked():
            self._settings.output_path_mode = OutputPathMode.PER_FILE
        else:
            self._settings.output_path_mode = OutputPathMode.CUSTOM
        self._update_custom_dir_controls()
        self._emit()

    def _on_browse_custom_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "출력 폴더 선택", str(self._settings.output_custom_dir)
        )
        if path:
            self._settings.output_custom_dir = Path(path)
            self._custom_dir_edit.setText(path)
            self._emit()

    def _on_prefix_changed(self, text: str) -> None:
        self._settings.output_prefix = text
        self._emit()

    def _on_suffix_changed(self, text: str) -> None:
        self._settings.output_suffix = text
        self._emit()

    def _on_quality_slider(self, value: int) -> None:
        self._quality_spin.blockSignals(True)
        self._quality_spin.setValue(value)
        self._quality_spin.blockSignals(False)
        self._settings.output_quality = value
        self._emit()

    def _on_quality_spin(self, value: int) -> None:
        self._quality_slider.blockSignals(True)
        self._quality_slider.setValue(value)
        self._quality_slider.blockSignals(False)
        self._settings.output_quality = value
        self._emit()

    def _on_exif_changed(self) -> None:
        s = self._settings
        s.exif_fill_mode = self._exif_mode_combo.currentData()
        s.exif_model_enabled = self._exif_model_cb.isChecked()
        s.exif_model = self._exif_model_edit.text()
        s.exif_make_enabled = self._exif_make_cb.isChecked()
        s.exif_make = self._exif_make_edit.text()
        s.exif_software_enabled = self._exif_software_cb.isChecked()
        s.exif_software = self._exif_software_edit.text()
        s.exif_date_enabled = self._exif_date_cb.isChecked()
        s.exif_date_now = self._exif_now_cb.isChecked()
        if not s.exif_date_now:
            s.exif_date = self._exif_date_edit.dateTime().toPyDateTime()
        self._update_exif_controls()
        self._emit()

    def _emit(self) -> None:
        self.settings_changed.emit(self._settings)


# ---------------------------------------------------------------------------
# Helper widget
# ---------------------------------------------------------------------------

class _LabeledSlider(QWidget):
    """Horizontal slider with a numeric spin box showing the current value."""

    valueChanged = pyqtSignal(int)

    def __init__(self, minimum: int, maximum: int, value: int, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(minimum, maximum)
        self._slider.setValue(value)

        self._spin = QSpinBox()
        self._spin.setRange(minimum, maximum)
        self._spin.setValue(value)
        self._spin.setFixedWidth(tokens.SPIN_WIDTH)

        layout.addWidget(self._slider)
        layout.addWidget(self._spin)

        self._slider.valueChanged.connect(self._on_slider)
        self._spin.valueChanged.connect(self._on_spin)

    def value(self) -> int:
        return self._slider.value()

    def setValue(self, value: int) -> None:
        self._slider.blockSignals(True)
        self._spin.blockSignals(True)
        self._slider.setValue(value)
        self._spin.setValue(value)
        self._slider.blockSignals(False)
        self._spin.blockSignals(False)

    def _on_slider(self, value: int) -> None:
        self._spin.blockSignals(True)
        self._spin.setValue(value)
        self._spin.blockSignals(False)
        self.valueChanged.emit(value)

    def _on_spin(self, value: int) -> None:
        self._slider.blockSignals(True)
        self._slider.setValue(value)
        self._slider.blockSignals(False)
        self.valueChanged.emit(value)
