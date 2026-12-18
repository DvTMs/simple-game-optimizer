"""Dark gaming UI theme, QSS stylesheet, and reusable custom widgets."""

from __future__ import annotations

import html

from PyQt6.QtCore import QPropertyAnimation, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.tweak_registry import TweakItem, TweakState


DARK_QSS = """
QMainWindow, QDialog, QWidget#RootCanvas {
    background-color: #0B0F17;
    color: #E5E7EB;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QWidget {
    color: #E5E7EB;
    font-family: "Segoe UI", "Inter", sans-serif;
}

QFrame#Sidebar {
    background-color: #0E1420;
    border-right: 1px solid #1E293B;
}

QFrame#TopBar {
    background-color: #0E1420;
    border-bottom: 1px solid #1E293B;
}

QFrame#AdminBanner {
    background-color: #2B1D0E;
    border-bottom: 1px solid #92400E;
}

QFrame#Card, QFrame#TweakCard, QFrame#StatCard {
    background-color: #121826;
    border: 1px solid #1F2A40;
    border-radius: 10px;
}

QFrame#TweakCard:hover {
    border: 1px solid #2E4063;
}

QPushButton#NavBtn {
    background-color: transparent;
    color: #94A3B8;
    border: none;
    border-radius: 8px;
    padding: 11px 14px;
    text-align: left;
    font-size: 13.5px;
    font-weight: 600;
}

QPushButton#NavBtn:hover {
    background-color: #172033;
    color: #F8FAFC;
}

QPushButton#NavBtn[active="true"] {
    background-color: #132A3E;
    color: #00E5FF;
    border-left: 3px solid #00E5FF;
}

QPushButton {
    background-color: #1B2436;
    color: #E2E8F0;
    border: 1px solid #2D3B55;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #233048;
    border-color: #3B4E70;
}

QPushButton:disabled {
    background-color: #141B29;
    color: #64748B;
    border-color: #1E293B;
}

QPushButton#PrimaryBtn {
    background-color: #0891B2;
    color: #FFFFFF;
    border: 1px solid #06B6D4;
}

QPushButton#PrimaryBtn:hover {
    background-color: #06B6D4;
}

QPushButton#SafeBtn {
    background-color: #059669;
    color: #FFFFFF;
    border: 1px solid #10B981;
}

QPushButton#SafeBtn:hover {
    background-color: #10B981;
}

QPushButton#DangerBtn {
    background-color: #991B1B;
    color: #FEE2E2;
    border: 1px solid #EF4444;
}

QPushButton#DangerBtn:hover {
    background-color: #B91C1C;
}

QPushButton#WarningBtn {
    background-color: #92400E;
    color: #FEF3C7;
    border: 1px solid #F59E0B;
}

QPushButton#LinkBtn {
    background-color: transparent;
    border: none;
    color: #38BDF8;
    padding: 2px 4px;
    text-align: left;
    font-weight: 600;
}

QPushButton#LinkBtn:hover {
    color: #00E5FF;
    text-decoration: underline;
}

QScrollArea {
    border: none;
    background-color: transparent;
}

QScrollArea > QWidget > QWidget {
    background-color: transparent;
}

QScrollBar:vertical {
    background: #0B0F17;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #27344B;
    min-height: 28px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #3B4F72;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QComboBox, QLineEdit, QPlainTextEdit, QTextEdit {
    background-color: #0E1420;
    color: #E2E8F0;
    border: 1px solid #26334D;
    border-radius: 6px;
    padding: 6px 10px;
}

QComboBox:focus, QLineEdit:focus {
    border-color: #00E5FF;
}

QComboBox QAbstractItemView {
    background-color: #121826;
    color: #E2E8F0;
    selection-background-color: #0891B2;
    border: 1px solid #26334D;
}

QCheckBox {
    spacing: 8px;
    color: #CBD5E1;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3B4E70;
    background-color: #0E1420;
}

QCheckBox::indicator:checked {
    background-color: #06B6D4;
    border-color: #00E5FF;
}

QTabWidget::pane {
    border: 1px solid #1F2A40;
    background-color: #0E1420;
    border-radius: 8px;
    padding: 8px;
}

QTabBar::tab {
    background-color: #121826;
    color: #94A3B8;
    padding: 9px 18px;
    margin-right: 4px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #182338;
    color: #00E5FF;
    border-bottom: 2px solid #00E5FF;
}

QTableWidget {
    background-color: #0E1420;
    alternate-background-color: #121A2A;
    gridline-color: #1F2A40;
    border: 1px solid #1F2A40;
    border-radius: 8px;
}

QHeaderView::section {
    background-color: #161F30;
    color: #94A3B8;
    padding: 7px;
    border: none;
    border-bottom: 1px solid #26334D;
    font-weight: 700;
}

QStatusBar {
    background-color: #0E1420;
    color: #94A3B8;
    border-top: 1px solid #1E293B;
}
"""


class ToggleSwitch(QWidget):
    """Smooth custom-painted toggle pill that emits toggled(bool) only on user clicks."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = checked
        self._offset = 24.0 if checked else 3.0
        self._busy = False
        self.setFixedSize(48, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"thumb_offset", self)
        self._anim.setDuration(140)

    def get_thumb_offset(self) -> float:
        return self._offset

    def set_thumb_offset(self, value: float) -> None:
        self._offset = value
        self.update()

    thumb_offset = pyqtProperty(float, fget=get_thumb_offset, fset=set_thumb_offset)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool, animate: bool = True) -> None:
        self._checked = bool(checked)
        target = 24.0 if self._checked else 3.0
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._offset)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._offset = target
            self.update()

    def setBusy(self, busy: bool) -> None:
        self._busy = busy
        self.setEnabled(not busy)
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled() and not self._busy:
            new_state = not self._checked
            self.setChecked(new_state, animate=True)
            self.toggled.emit(new_state)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        if not self.isEnabled():
            track_color = QColor("#1E293B")
            thumb_color = QColor("#64748B")
        elif self._checked:
            track_color = QColor("#06B6D4")
            thumb_color = QColor("#FFFFFF")
        else:
            track_color = QColor("#28354D")
            thumb_color = QColor("#CBD5E1")

        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, self.width(), self.height()), 13, 13)
        p.fillPath(path, track_color)

        p.setBrush(thumb_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(self._offset, 3.0, 20.0, 20.0))


def make_badge(text: str, kind: str = "neutral") -> QLabel:
    """Create a styled pill badge ('safe', 'caution', 'info', 'danger', 'neutral')."""
    palette = {
        "safe": ("#064E3B", "#34D399", "#059669"),
        "caution": ("#451A03", "#FBBF24", "#D97706"),
        "info": ("#0C4A6E", "#38BDF8", "#0284C7"),
        "danger": ("#450A0A", "#F87171", "#DC2626"),
        "neutral": ("#1E293B", "#94A3B8", "#334155"),
    }
    bg, fg, border = palette.get(kind, palette["neutral"])
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"background-color: {bg}; color: {fg}; border: 1px solid {border}; "
        "border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
    )
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return lbl


def make_section_header(title: str, subtitle: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 6, 0, 4)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
    t.setStyleSheet("color: #F8FAFC;")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setStyleSheet("color: #94A3B8; font-size: 12px;")
        s.setWordWrap(True)
        lay.addWidget(s)
    return box


class TweakCard(QFrame):
    """Card widget displaying a live-read Windows/Network/GPU tweak with risk badge and toggle."""

    toggled_requested = pyqtSignal(str, bool, object)  # tweak_id, target_enabled, selected_option

    def __init__(self, item: TweakItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setObjectName("TweakCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)

        title_lbl = QLabel(item.name)
        title_lbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title_lbl.setStyleSheet("color: #F1F5F9;")
        title_lbl.setWordWrap(True)
        header.addWidget(title_lbl, 1)

        risk_kind = "safe" if item.risk == "Safe" else "caution"
        header.addWidget(make_badge(item.risk.upper(), risk_kind))

        if item.requires_admin:
            header.addWidget(make_badge("ADMIN", "info"))
        if item.requires_reboot:
            header.addWidget(make_badge("REBOOT", "caution"))

        self.option_combo: QComboBox | None = None
        if item.options:
            self.option_combo = QComboBox()
            self.option_combo.addItems(item.options)
            if item.default_option and item.default_option in item.options:
                self.option_combo.setCurrentText(item.default_option)
            self.option_combo.setFixedWidth(120)
            self.option_combo.currentTextChanged.connect(self._on_option_changed)
            header.addWidget(self.option_combo)

        self.switch = ToggleSwitch(False)
        self.switch.toggled.connect(self._on_toggled)
        header.addWidget(self.switch)
        root.addLayout(header)

        # Description
        desc_lbl = QLabel(item.description)
        desc_lbl.setStyleSheet("color: #94A3B8; font-size: 12.5px;")
        desc_lbl.setWordWrap(True)
        root.addWidget(desc_lbl)

        # Bottom live status + technical details toggle
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.status_lbl = QLabel("State: Checking...")
        self.status_lbl.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 600;")
        footer.addWidget(self.status_lbl, 1)

        self.details_btn = QPushButton("Details ▾")
        self.details_btn.setObjectName("LinkBtn")
        self.details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_btn.clicked.connect(self._toggle_details)
        footer.addWidget(self.details_btn)
        root.addLayout(footer)

        self.details_box = QFrame()
        self.details_box.setStyleSheet(
            "background-color: #0B0F17; border: 1px solid #1E293B; border-radius: 6px;"
        )
        d_lay = QVBoxLayout(self.details_box)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(6)

        if item.what_it_does:
            what_lbl = QLabel(
                f"<b style='color:#38BDF8;'>What it does:</b> "
                f"<span style='color:#E2E8F0;'>{html.escape(item.what_it_does)}</span>"
            )
            what_lbl.setTextFormat(Qt.TextFormat.RichText)
            what_lbl.setWordWrap(True)
            what_lbl.setStyleSheet("border: none; background: transparent; font-size: 12px;")
            d_lay.addWidget(what_lbl)

        if item.example:
            ex_lbl = QLabel(
                f"<b style='color:#34D399;'>Example:</b> "
                f"<span style='color:#CBD5E1;'>{html.escape(item.example)}</span>"
            )
            ex_lbl.setTextFormat(Qt.TextFormat.RichText)
            ex_lbl.setWordWrap(True)
            ex_lbl.setStyleSheet("border: none; background: transparent; font-size: 12px;")
            d_lay.addWidget(ex_lbl)

        tech_lbl = QLabel(
            f"<b style='color:#94A3B8; font-family: \"Segoe UI\", sans-serif;'>Under the hood:</b> "
            f"<span style='color:#64748B; font-family: Consolas, monospace;'>{html.escape(item.technical_details)}</span>"
        )
        tech_lbl.setTextFormat(Qt.TextFormat.RichText)
        tech_lbl.setWordWrap(True)
        tech_lbl.setStyleSheet("border: none; background: transparent; font-size: 11.5px;")
        d_lay.addWidget(tech_lbl)

        self.details_box.setVisible(False)
        root.addWidget(self.details_box)

    def _toggle_details(self) -> None:
        visible = not self.details_box.isVisible()
        self.details_box.setVisible(visible)
        self.details_btn.setText("Details ▴" if visible else "Details ▾")

    def _on_toggled(self, checked: bool) -> None:
        opt = self.option_combo.currentText() if self.option_combo else None
        self.toggled_requested.emit(self.item.id, checked, opt)

    def _on_option_changed(self, new_opt: str) -> None:
        if self.switch.isChecked():
            self.toggled_requested.emit(self.item.id, True, new_opt)

    def set_busy(self, busy: bool) -> None:
        self.switch.setBusy(busy)
        if self.option_combo:
            self.option_combo.setEnabled(not busy)

    def update_state(self, state: TweakState) -> None:
        self.switch.blockSignals(True)
        self.switch.setChecked(state.enabled, animate=False)
        self.switch.blockSignals(False)

        if self.option_combo and state.selected_option and state.selected_option in self.item.options:
            self.option_combo.blockSignals(True)
            self.option_combo.setCurrentText(state.selected_option)
            self.option_combo.blockSignals(False)

        if state.error:
            self.status_lbl.setText(f"State: {state.status_text} ({state.error})")
            self.status_lbl.setStyleSheet("color: #F59E0B; font-size: 12px; font-weight: 600;")
        elif state.enabled:
            self.status_lbl.setText(f"State: {state.status_text}")
            self.status_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 600;")
        else:
            self.status_lbl.setText(f"State: {state.status_text}")
            self.status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
