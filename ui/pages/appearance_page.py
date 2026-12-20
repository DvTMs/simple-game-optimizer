"""Appearance & Theme Customizer page with preset swatch cards, live color pickers, and geometry controls."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.theme_manager import (
    VALID_DENSITIES,
    VALID_FONTS,
    VALID_TOGGLE_STYLES,
    ThemeConfig,
    ThemeManager,
    contrast_text,
    is_valid_hex,
)
from ui.theme import (
    ToggleSwitch,
    density_metrics,
    get_active_theme,
    make_badge,
    make_section_header,
    status_color,
)

COLOR_LABELS: list[tuple[str, str]] = [
    ("accent_primary", "Primary Accent"),
    ("accent_secondary", "Secondary Accent"),
    ("bg_canvas", "Canvas Background"),
    ("bg_surface", "Surface / Sidebar"),
    ("bg_card", "Card Background"),
    ("border_color", "Border Color"),
    ("text_primary", "Primary Text"),
    ("text_muted", "Muted Text"),
    ("safe_color", "Safe Status"),
    ("caution_color", "Caution Status"),
    ("danger_color", "Danger Status"),
]


class _SwatchStrip(QWidget):
    """Compact horizontal color strip showing a preset's palette."""

    def __init__(self, colors: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors = colors
        self.setFixedHeight(22)

    def set_colors(self, colors: list[str]) -> None:
        self._colors = colors
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self._colors:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(0.0, 0.0, float(self.width()), float(self.height()), 5.0, 5.0)
        p.setClipPath(clip)
        seg_w = self.width() / len(self._colors)
        for i, col in enumerate(self._colors):
            x = int(round(i * seg_w))
            w = int(round((i + 1) * seg_w)) - x
            p.fillRect(x, 0, w, self.height(), QColor(col))


class _PresetSwatchCard(QFrame):
    """Clickable visual preset card displaying palette swatches and active highlight."""

    clicked = pyqtSignal(str)

    def __init__(self, preset: ThemeConfig, selected: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preset_name = preset.name
        self.setObjectName("SwatchCard")
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        strip = _SwatchStrip(
            [
                preset.bg_canvas,
                preset.bg_card,
                preset.border_color,
                preset.accent_primary,
                preset.accent_secondary,
                preset.safe_color,
            ]
        )
        lay.addWidget(strip)

        row = QHBoxLayout()
        row.setSpacing(4)
        name_lbl = QLabel(preset.name)
        name_lbl.setObjectName("CardTitle")
        name_lbl.setWordWrap(True)
        row.addWidget(name_lbl, 1)
        if preset.is_custom:
            row.addWidget(make_badge("CUSTOM", "info"))
        elif selected:
            row.addWidget(make_badge("ACTIVE", "safe"))
        lay.addLayout(row)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.preset_name)
        super().mouseReleaseEvent(event)


class _ColorPickerRow(QWidget):
    """Label + clickable swatch button (QColorDialog) + live hex edit."""

    color_changed = pyqtSignal(str, str)  # field_name, hex_value

    def __init__(self, field_name: str, label: str, initial_hex: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.field_name = field_name
        self._hex = initial_hex.upper()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(6)

        lbl = QLabel(label)
        lbl.setMinimumWidth(116)
        lay.addWidget(lbl)

        self.swatch_btn = QPushButton()
        self.swatch_btn.setFixedSize(36, 26)
        self.swatch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swatch_btn.setToolTip(f"Pick {label} color")
        self.swatch_btn.clicked.connect(self._open_dialog)
        lay.addWidget(self.swatch_btn)

        self.hex_edit = QLineEdit(self._hex)
        self.hex_edit.setFixedWidth(84)
        self.hex_edit.setMaxLength(7)
        self.hex_edit.setPlaceholderText("#RRGGBB")
        self.hex_edit.textEdited.connect(self._on_text_edited)
        lay.addWidget(self.hex_edit)
        lay.addStretch(1)

        self._update_swatch_style(self._hex)

    def _update_swatch_style(self, hex_val: str) -> None:
        fg = contrast_text(hex_val)
        bd = get_active_theme().border_color
        self.swatch_btn.setStyleSheet(
            f"background-color: {hex_val}; color: {fg}; border: 1px solid {bd}; "
            f"border-radius: 5px; padding: 0px;"
        )

    def set_hex(self, hex_val: str) -> None:
        self._hex = hex_val.upper()
        self.hex_edit.blockSignals(True)
        self.hex_edit.setText(self._hex)
        self.hex_edit.blockSignals(False)
        self._update_swatch_style(self._hex)

    def refresh_border(self) -> None:
        self._update_swatch_style(self._hex)

    def _open_dialog(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._hex), self, f"Select {self.field_name}")
        if chosen.isValid():
            val = chosen.name().upper()
            self.set_hex(val)
            self.color_changed.emit(self.field_name, val)

    def _on_text_edited(self, text: str) -> None:
        candidate = text.strip()
        if candidate and not candidate.startswith("#"):
            candidate = "#" + candidate
        if is_valid_hex(candidate):
            val = candidate.upper()
            self._hex = val
            self._update_swatch_style(val)
            self.color_changed.emit(self.field_name, val)


class AppearancePage(QScrollArea):
    """Live theme customizer with built-in presets, custom presets, color pickers, and geometry controls."""

    theme_changed = pyqtSignal(object)  # emits ThemeConfig

    def __init__(self, theme_manager: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme_manager = theme_manager
        self._color_rows: dict[str, _ColorPickerRow] = {}
        self._swatch_cards: list[_PresetSwatchCard] = []
        self._syncing = False

        self.setWidgetResizable(True)
        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(14)

        # Header banner
        banner = QFrame()
        banner.setObjectName("Card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(20, 16, 20, 16)
        b_lay.setSpacing(12)

        title_col = QVBoxLayout()
        title_lbl = QLabel("Appearance & Theme Customizer")
        title_lbl.setObjectName("HeroTitle")
        title_col.addWidget(title_lbl)

        sub_lbl = QLabel(
            "Switch between 8 curated themes or customize every single color, corner radius, border width, "
            "accent tint, density, font, and toggle style live — no restart required."
        )
        sub_lbl.setObjectName("SubText")
        sub_lbl.setWordWrap(True)
        title_col.addWidget(sub_lbl)
        b_lay.addLayout(title_col, 1)

        self.active_badge = make_badge("CRIMSON FORGE", "info")
        b_lay.addWidget(self.active_badge, alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._root_lay.addWidget(banner)

        # Preset Swatch Gallery
        self._root_lay.addWidget(
            make_section_header(
                "Theme Presets",
                "Click any swatch card to apply it instantly across every page and widget.",
            )
        )
        self.preset_grid_holder = QWidget()
        self.preset_grid = QGridLayout(self.preset_grid_holder)
        self.preset_grid.setContentsMargins(0, 0, 0, 0)
        self.preset_grid.setSpacing(10)
        self._root_lay.addWidget(self.preset_grid_holder)

        # Live Preview Card
        self._root_lay.addWidget(
            make_section_header(
                "Live Preview",
                "See how headings, badges, toggles, buttons, and status text look under your current settings.",
            )
        )
        preview = QFrame()
        preview.setObjectName("PreviewCard")
        pv_lay = QVBoxLayout(preview)
        pv_lay.setContentsMargins(18, 16, 18, 16)
        pv_lay.setSpacing(10)

        pv_head = QHBoxLayout()
        pv_title = QLabel("Sample Optimization Card — Low Latency Mode")
        pv_title.setObjectName("HeroTitle")
        pv_head.addWidget(pv_title, 1)
        self.preview_switch = ToggleSwitch(True)
        pv_head.addWidget(self.preview_switch)
        pv_lay.addLayout(pv_head)

        pv_desc = QLabel(
            "Adjust any color or slider below and watch this preview card and the entire app update in real time."
        )
        pv_desc.setObjectName("SubText")
        pv_desc.setWordWrap(True)
        pv_lay.addWidget(pv_desc)

        badge_row = QHBoxLayout()
        badge_row.setSpacing(8)
        badge_row.addWidget(make_badge("SAFE", "safe"))
        badge_row.addWidget(make_badge("CAUTION", "caution"))
        badge_row.addWidget(make_badge("INFO", "info"))
        badge_row.addWidget(make_badge("DANGER", "danger"))
        badge_row.addWidget(make_badge("NEUTRAL", "neutral"))
        badge_row.addStretch(1)
        pv_lay.addLayout(badge_row)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        p_primary = QPushButton("Primary Action")
        p_primary.setObjectName("PrimaryBtn")
        p_safe = QPushButton("Apply Safe")
        p_safe.setObjectName("SafeBtn")
        p_warn = QPushButton("Caution")
        p_warn.setObjectName("WarningBtn")
        p_danger = QPushButton("Undo All")
        p_danger.setObjectName("DangerBtn")
        p_default = QPushButton("Default Button")
        for b in (p_primary, p_safe, p_warn, p_danger, p_default):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        pv_lay.addLayout(btn_row)

        self.preview_status_lbl = QLabel("State: Active — Live theme rendering verified")
        pv_lay.addWidget(self.preview_status_lbl)
        self._root_lay.addWidget(preview)

        # Colors + Geometry/Typography stacked cleanly to avoid horizontal overflow at 1240px
        self._root_lay.addWidget(
            make_section_header(
                "Customize Colors, Geometry & Typography",
                "Changes auto-save to data/theme_settings.json as you adjust.",
            )
        )
        cust_row = QHBoxLayout()
        cust_row.setSpacing(12)

        # Colors Card
        colors_card = QFrame()
        colors_card.setObjectName("Card")
        col_lay = QVBoxLayout(colors_card)
        col_lay.setContentsMargins(14, 12, 14, 12)
        col_lay.setSpacing(8)
        c_title = QLabel("Palette Colors (11)")
        c_title.setObjectName("CardTitle")
        col_lay.addWidget(c_title)

        c_grid = QGridLayout()
        c_grid.setSpacing(6)
        active = self.theme_manager.get_active_theme()
        for idx, (field_name, label) in enumerate(COLOR_LABELS):
            picker = _ColorPickerRow(field_name, label, getattr(active, field_name))
            picker.color_changed.connect(self._on_color_changed)
            self._color_rows[field_name] = picker
            c_grid.addWidget(picker, idx // 2, idx % 2)
        col_lay.addLayout(c_grid)
        cust_row.addWidget(colors_card, 3)

        # Geometry & Typography Card
        geo_card = QFrame()
        geo_card.setObjectName("Card")
        g_lay = QVBoxLayout(geo_card)
        g_lay.setContentsMargins(14, 12, 14, 12)
        g_lay.setSpacing(8)
        g_title = QLabel("Geometry, Typography & Toggles")
        g_title.setObjectName("CardTitle")
        g_lay.addWidget(g_title)

        self.card_radius_slider, self.card_radius_val = self._add_slider(
            g_lay, "Card Radius", 0, 18, active.card_radius, "px", "card_radius"
        )
        self.btn_radius_slider, self.btn_radius_val = self._add_slider(
            g_lay, "Button Radius", 0, 14, active.button_radius, "px", "button_radius"
        )
        self.border_width_slider, self.border_width_val = self._add_slider(
            g_lay, "Border Width", 0, 2, active.border_width, "px", "border_width"
        )
        self.accent_tint_slider, self.accent_tint_val = self._add_slider(
            g_lay, "Accent Tint", 0, 100, active.accent_tint_pct, "%", "accent_tint_pct"
        )
        self.font_size_slider, self.font_size_val = self._add_slider(
            g_lay, "Font Size", 11, 16, active.font_size, "px", "font_size"
        )

        self.density_combo = self._add_combo(g_lay, "Density", list(VALID_DENSITIES), active.density, "density")
        self.font_combo = self._add_combo(g_lay, "Font Family", list(VALID_FONTS), active.font_family, "font_family")
        self.toggle_combo = self._add_combo(
            g_lay, "Toggle Style", list(VALID_TOGGLE_STYLES), active.toggle_style, "toggle_style"
        )
        g_lay.addStretch(1)
        cust_row.addWidget(geo_card, 2)
        self._root_lay.addLayout(cust_row)

        # Preset Management Action Bar
        act_card = QFrame()
        act_card.setObjectName("Card")
        act_lay = QHBoxLayout(act_card)
        act_lay.setContentsMargins(16, 12, 16, 12)
        act_lay.setSpacing(10)

        self.btn_save_custom = QPushButton("Save as Custom Preset")
        self.btn_save_custom.setObjectName("PrimaryBtn")
        self.btn_save_custom.clicked.connect(self._save_custom_preset)
        act_lay.addWidget(self.btn_save_custom)

        self.btn_delete_custom = QPushButton("Delete Custom Preset")
        self.btn_delete_custom.setObjectName("DangerBtn")
        self.btn_delete_custom.clicked.connect(self._delete_custom_preset)
        act_lay.addWidget(self.btn_delete_custom)

        self.btn_reset = QPushButton("Reset Current Preset")
        self.btn_reset.setObjectName("WarningBtn")
        self.btn_reset.clicked.connect(self._reset_current_preset)
        act_lay.addWidget(self.btn_reset)

        act_lay.addStretch(1)

        self.btn_export = QPushButton("Export Theme JSON")
        self.btn_export.clicked.connect(self._export_theme)
        act_lay.addWidget(self.btn_export)

        self.btn_import = QPushButton("Import Theme JSON")
        self.btn_import.clicked.connect(self._import_theme)
        act_lay.addWidget(self.btn_import)

        self._root_lay.addWidget(act_card)
        self._root_lay.addStretch(1)

        self._rebuild_preset_grid()
        self.sync_from_manager()

    def _add_slider(
        self,
        parent_lay: QVBoxLayout,
        label: str,
        low: int,
        high: int,
        initial: int,
        unit: str,
        field_name: str,
    ) -> tuple[QSlider, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel(label)
        lbl.setMinimumWidth(105)
        row.addWidget(lbl)

        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(initial)
        row.addWidget(slider, 1)

        val_lbl = QLabel(f"{initial}{unit}")
        val_lbl.setMinimumWidth(42)
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val_lbl.setObjectName("AccentText")
        row.addWidget(val_lbl)

        def _changed(v: int) -> None:
            val_lbl.setText(f"{v}{unit}")
            if not self._syncing:
                cfg = self.theme_manager.update_current(**{field_name: v})
                self.theme_changed.emit(cfg)

        slider.valueChanged.connect(_changed)
        parent_lay.addLayout(row)
        return slider, val_lbl

    def _add_combo(
        self,
        parent_lay: QVBoxLayout,
        label: str,
        options: list[str],
        initial: str,
        field_name: str,
    ) -> QComboBox:
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl = QLabel(label)
        lbl.setMinimumWidth(105)
        row.addWidget(lbl)

        combo = QComboBox()
        combo.addItems(options)
        if initial in options:
            combo.setCurrentText(initial)
        row.addWidget(combo, 1)

        def _changed(text: str) -> None:
            if not self._syncing:
                cfg = self.theme_manager.update_current(**{field_name: text})
                self.theme_changed.emit(cfg)

        combo.currentTextChanged.connect(_changed)
        parent_lay.addLayout(row)
        return combo

    def _rebuild_preset_grid(self) -> None:
        while self.preset_grid.count():
            item = self.preset_grid.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        self._swatch_cards.clear()

        active_preset_name = self.theme_manager.get_active_preset_name()
        presets = self.theme_manager.get_all_presets()
        cols = 4
        for c in range(cols):
            self.preset_grid.setColumnStretch(c, 1)
        for idx, preset in enumerate(presets):
            card = _PresetSwatchCard(preset, selected=(preset.name == active_preset_name))
            card.clicked.connect(self._on_preset_clicked)
            self._swatch_cards.append(card)
            self.preset_grid.addWidget(card, idx // cols, idx % cols)

    def sync_from_manager(self) -> None:
        """Sync all controls to the active theme in ThemeManager without emitting signals."""
        self._syncing = True
        try:
            cfg = self.theme_manager.get_active_theme()
            active_name = self.theme_manager.get_active_preset_name()
            self.active_badge.setText(active_name.upper())

            for field_name, picker in self._color_rows.items():
                picker.set_hex(getattr(cfg, field_name))

            self.card_radius_slider.setValue(cfg.card_radius)
            self.card_radius_val.setText(f"{cfg.card_radius}px")
            self.btn_radius_slider.setValue(cfg.button_radius)
            self.btn_radius_val.setText(f"{cfg.button_radius}px")
            self.border_width_slider.setValue(cfg.border_width)
            self.border_width_val.setText(f"{cfg.border_width}px")
            self.accent_tint_slider.setValue(cfg.accent_tint_pct)
            self.accent_tint_val.setText(f"{cfg.accent_tint_pct}%")
            self.font_size_slider.setValue(cfg.font_size)
            self.font_size_val.setText(f"{cfg.font_size}px")

            self.density_combo.setCurrentText(cfg.density)
            self.font_combo.setCurrentText(cfg.font_family)
            self.toggle_combo.setCurrentText(cfg.toggle_style)

            is_custom_active = not self.theme_manager.is_builtin(active_name)
            self.btn_delete_custom.setEnabled(is_custom_active)
        finally:
            self._syncing = False

        self.apply_theme(self.theme_manager.get_active_theme())

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"])
        self.preview_switch.apply_theme(t)
        self.preview_status_lbl.setStyleSheet(
            f"color: {status_color('safe', t)}; font-weight: 600;"
        )
        for picker in self._color_rows.values():
            picker.refresh_border()

    def _on_preset_clicked(self, name: str) -> None:
        cfg = self.theme_manager.select_preset(name)
        self._rebuild_preset_grid()
        self.sync_from_manager()
        self.theme_changed.emit(cfg)

    def _on_color_changed(self, field_name: str, hex_val: str) -> None:
        if self._syncing:
            return
        cfg = self.theme_manager.update_current(**{field_name: hex_val})
        self.theme_changed.emit(cfg)

    def _save_custom_preset(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "Save Custom Theme Preset",
            "Enter a name for your custom preset:",
        )
        if not ok or not name.strip():
            return
        try:
            cfg = self.theme_manager.save_custom_preset(name.strip())
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot Save Preset", str(exc))
            return
        self._rebuild_preset_grid()
        self.sync_from_manager()
        self.theme_changed.emit(cfg)

    def _delete_custom_preset(self) -> None:
        active_name = self.theme_manager.get_active_preset_name()
        if self.theme_manager.is_builtin(active_name):
            QMessageBox.information(self, "Built-in Preset", "Built-in presets cannot be deleted.")
            return
        ans = QMessageBox.question(
            self,
            "Delete Custom Preset",
            f"Delete custom preset '{active_name}' and revert to default?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.theme_manager.delete_custom_preset(active_name)
        self._rebuild_preset_grid()
        self.sync_from_manager()
        self.theme_changed.emit(self.theme_manager.get_active_theme())

    def _reset_current_preset(self) -> None:
        cfg = self.theme_manager.reset_current_preset()
        self._rebuild_preset_grid()
        self.sync_from_manager()
        self.theme_changed.emit(cfg)

    def _export_theme(self) -> None:
        active = self.theme_manager.get_active_theme()
        suggested = active.name.lower().replace(" ", "_") + ".json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Theme JSON", suggested, "JSON Files (*.json)"
        )
        if not path:
            return
        try:
            self.theme_manager.export_theme(path, active)
            QMessageBox.information(self, "Theme Exported", f"Saved theme to:\n{path}")
        except OSError as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _import_theme(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Theme JSON", "", "JSON Files (*.json)"
        )
        if not path:
            return
        try:
            cfg = self.theme_manager.import_theme(path, save_as_custom=True)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Import Failed", f"Could not import theme JSON:\n{exc}")
            return
        self._rebuild_preset_grid()
        self.sync_from_manager()
        self.theme_changed.emit(cfg)
