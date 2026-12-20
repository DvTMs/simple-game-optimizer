"""Dynamic multi-theme QSS builder and live-retheming custom widgets."""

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

from core.theme_manager import (
    DEFAULT_THEME,
    ThemeConfig,
    contrast_text,
    mix_hex,
)
from core.tweak_registry import TweakItem, TweakState

_active_theme: ThemeConfig = DEFAULT_THEME.copy()


def get_active_theme() -> ThemeConfig:
    """Return a copy of the currently active ThemeConfig."""
    return _active_theme.copy()


def set_active_theme(cfg: ThemeConfig) -> ThemeConfig:
    """Set the module-level active ThemeConfig used by custom-painted widgets and helpers."""
    global _active_theme
    _active_theme = cfg.sanitized()
    return _active_theme.copy()


def density_metrics(density: str) -> dict[str, int]:
    """Return padding/spacing numbers matching Compact / Comfortable / Spacious."""
    if density == "Compact":
        return {
            "nav_v": 7,
            "nav_h": 10,
            "btn_v": 5,
            "btn_h": 10,
            "tab_v": 6,
            "tab_h": 12,
            "hdr_p": 5,
            "card_v": 10,
            "card_h": 12,
            "card_gap": 5,
            "page_v": 14,
            "page_h": 16,
            "page_gap": 10,
        }
    if density == "Spacious":
        return {
            "nav_v": 14,
            "nav_h": 16,
            "btn_v": 10,
            "btn_h": 18,
            "tab_v": 12,
            "tab_h": 22,
            "hdr_p": 10,
            "card_v": 18,
            "card_h": 20,
            "card_gap": 11,
            "page_v": 26,
            "page_h": 28,
            "page_gap": 18,
        }
    return {
        "nav_v": 11,
        "nav_h": 14,
        "btn_v": 7,
        "btn_h": 14,
        "tab_v": 9,
        "tab_h": 18,
        "hdr_p": 7,
        "card_v": 14,
        "card_h": 16,
        "card_gap": 8,
        "page_v": 20,
        "page_h": 24,
        "page_gap": 14,
    }


def badge_palette(kind: str, cfg: ThemeConfig | None = None) -> tuple[str, str, str]:
    """Return (bg, fg, border) hex colors for a semantic badge kind."""
    t = cfg or _active_theme
    palettes = {
        "safe": (
            mix_hex(t.bg_card, t.safe_color, 0.18),
            mix_hex(t.safe_color, "#FFFFFF", 0.20),
            mix_hex(t.safe_color, t.bg_card, 0.25),
        ),
        "caution": (
            mix_hex(t.bg_card, t.caution_color, 0.18),
            mix_hex(t.caution_color, "#FFFFFF", 0.20),
            mix_hex(t.caution_color, t.bg_card, 0.25),
        ),
        "info": (
            mix_hex(t.bg_card, t.accent_secondary, 0.18),
            mix_hex(t.accent_secondary, "#FFFFFF", 0.18),
            mix_hex(t.accent_secondary, t.bg_card, 0.25),
        ),
        "danger": (
            mix_hex(t.bg_card, t.danger_color, 0.20),
            mix_hex(t.danger_color, "#FFFFFF", 0.22),
            mix_hex(t.danger_color, t.bg_card, 0.22),
        ),
        "neutral": (
            mix_hex(t.bg_card, t.border_color, 0.55),
            t.text_muted,
            t.border_color,
        ),
    }
    return palettes.get(kind, palettes["neutral"])


def status_color(kind: str, cfg: ThemeConfig | None = None) -> str:
    """Resolve a semantic status color from the active theme."""
    t = cfg or _active_theme
    mapping = {
        "safe": mix_hex(t.safe_color, "#FFFFFF", 0.15),
        "caution": mix_hex(t.caution_color, "#FFFFFF", 0.12),
        "danger": mix_hex(t.danger_color, "#FFFFFF", 0.15),
        "accent": t.accent_primary,
        "secondary": t.accent_secondary,
        "muted": t.text_muted,
        "text": t.text_primary,
    }
    return mapping.get(kind, t.text_primary)


def build_qss(cfg: ThemeConfig) -> str:
    """Generate the complete PyQt6 QSS stylesheet dynamically from ThemeConfig."""
    t = cfg.sanitized()
    m = density_metrics(t.density)

    tint = t.accent_tint_pct / 100.0
    bw = t.border_width
    card_r = t.card_radius
    btn_r = t.button_radius
    input_r = max(0, min(card_r, btn_r))
    fs = t.font_size
    font_q = f'"{t.font_family}", "Segoe UI", sans-serif'

    # Derived colors
    card_hover_border = mix_hex(t.border_color, t.accent_primary, min(1.0, 0.25 + tint * 0.65))
    nav_hover_bg = mix_hex(t.bg_surface, t.text_primary, 0.08)
    nav_active_bg = mix_hex(t.bg_surface, t.accent_primary, tint)
    nav_active_fg = mix_hex(t.accent_primary, t.text_primary, 0.10) if tint > 0.4 else t.accent_primary

    btn_bg = mix_hex(t.bg_card, t.border_color, 0.45)
    btn_hover_bg = mix_hex(btn_bg, t.text_primary, 0.09)
    btn_border = mix_hex(t.border_color, t.text_muted, 0.18)
    btn_hover_border = mix_hex(btn_border, t.accent_primary, 0.35)
    btn_dis_bg = mix_hex(t.bg_canvas, t.bg_card, 0.6)
    btn_dis_fg = mix_hex(t.text_muted, t.bg_canvas, 0.42)

    primary_bg = mix_hex(t.accent_primary, t.bg_canvas, 0.14)
    primary_hover = t.accent_primary
    primary_fg = contrast_text(primary_bg)
    primary_hover_fg = contrast_text(primary_hover)
    primary_border = mix_hex(t.accent_primary, "#FFFFFF", 0.14)

    safe_bg = mix_hex(t.safe_color, t.bg_canvas, 0.18)
    safe_hover = t.safe_color
    safe_fg = contrast_text(safe_bg)

    danger_bg = mix_hex(t.danger_color, t.bg_canvas, 0.35)
    danger_hover = mix_hex(t.danger_color, t.bg_canvas, 0.18)
    danger_fg = contrast_text(danger_bg)

    warn_bg = mix_hex(t.caution_color, t.bg_canvas, 0.42)
    warn_hover = mix_hex(t.caution_color, t.bg_canvas, 0.25)
    warn_fg = mix_hex(t.caution_color, "#FFFFFF", 0.65)
    warn_banner_bg = mix_hex(t.bg_canvas, t.caution_color, 0.18)
    warn_banner_border = mix_hex(t.caution_color, t.bg_canvas, 0.25)

    sub_box_bg = mix_hex(t.bg_canvas, t.bg_surface, 0.45)
    table_alt_bg = mix_hex(t.bg_surface, t.bg_card, 0.65)
    header_bg = mix_hex(t.bg_card, t.border_color, 0.28)
    scroll_handle = mix_hex(t.border_color, t.text_muted, 0.25)
    scroll_hover = mix_hex(t.border_color, t.accent_primary, 0.45)
    tab_sel_bg = mix_hex(t.bg_card, t.accent_primary, tint * 0.65)
    swatch_sel_bg = mix_hex(t.bg_card, t.accent_primary, tint * 0.55)
    combo_sel_bg = mix_hex(t.bg_card, t.accent_primary, max(0.28, tint))
    combo_sel_fg = contrast_text(combo_sel_bg)

    link_fg = t.accent_secondary
    link_hover = t.accent_primary

    sub_text_fg = mix_hex(t.text_muted, t.text_primary, 0.45)
    border_rule = f"{bw}px solid {t.border_color}" if bw > 0 else "none"
    card_hover_rule = f"{bw}px solid {card_hover_border}" if bw > 0 else "none"
    accent_border_rule = f"{max(1, bw)}px solid {t.accent_primary}"

    safe_b_bg, safe_b_fg, safe_b_bd = badge_palette("safe", t)
    caut_b_bg, caut_b_fg, caut_b_bd = badge_palette("caution", t)
    info_b_bg, info_b_fg, info_b_bd = badge_palette("info", t)
    dang_b_bg, dang_b_fg, dang_b_bd = badge_palette("danger", t)
    neut_b_bg, neut_b_fg, neut_b_bd = badge_palette("neutral", t)

    badge_r = max(0, min(8, btn_r))
    nav_r = max(0, btn_r + 1)

    return f"""
QMainWindow, QDialog, QWidget#RootCanvas {{
    background-color: {t.bg_canvas};
    color: {t.text_primary};
    font-family: {font_q};
    font-size: {fs}px;
}}

QWidget {{
    color: {t.text_primary};
    font-family: {font_q};
    font-size: {fs}px;
}}

QFrame#Sidebar {{
    background-color: {t.bg_surface};
    border-right: {border_rule};
}}

QFrame#TopBar {{
    background-color: {t.bg_surface};
    border-bottom: {border_rule};
}}

QFrame#AdminBanner {{
    background-color: {warn_banner_bg};
    border-bottom: 1px solid {warn_banner_border};
}}

QLabel#WarnBannerText {{
    color: {warn_fg};
    font-weight: 600;
}}

QFrame#TweakWarnBox {{
    background-color: {warn_banner_bg};
    border: 1px solid {warn_banner_border};
    border-radius: {btn_r}px;
}}

QLabel#BrandTitle {{
    color: {t.accent_primary};
    font-size: {fs + 1}px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLabel#HeroTitle {{
    color: {t.accent_primary};
    font-size: {fs + 3}px;
    font-weight: 700;
}}

QLabel#SectionTitle {{
    color: {t.text_primary};
    font-size: {fs + 1}px;
    font-weight: 700;
}}

QLabel#SectionSubtitle, QLabel#MutedText {{
    color: {t.text_muted};
    font-size: {max(10, fs - 1)}px;
}}

QLabel#SubText {{
    color: {sub_text_fg};
    font-size: {max(10, fs - 0)}px;
}}

QLabel#CardTitle {{
    color: {t.text_primary};
    font-size: {max(11, fs)}px;
    font-weight: 700;
}}

QLabel#StatTitle {{
    color: {t.text_muted};
    font-size: {max(10, fs - 2)}px;
    font-weight: 700;
    letter-spacing: 0.6px;
}}

QLabel#AccentText {{
    color: {t.accent_secondary};
    font-weight: 600;
}}

QLabel#WarnBox {{
    color: {caut_b_fg};
    background-color: {caut_b_bg};
    border: 1px solid {caut_b_bd};
    border-radius: {input_r}px;
    padding: 10px;
}}

QLabel#Badge {{
    border-radius: {badge_r}px;
    padding: 2px 8px;
    font-size: {max(9, fs - 2)}px;
    font-weight: 700;
}}

QLabel#Badge[kind="safe"] {{
    background-color: {safe_b_bg};
    color: {safe_b_fg};
    border: 1px solid {safe_b_bd};
}}

QLabel#Badge[kind="caution"] {{
    background-color: {caut_b_bg};
    color: {caut_b_fg};
    border: 1px solid {caut_b_bd};
}}

QLabel#Badge[kind="info"] {{
    background-color: {info_b_bg};
    color: {info_b_fg};
    border: 1px solid {info_b_bd};
}}

QLabel#Badge[kind="danger"] {{
    background-color: {dang_b_bg};
    color: {dang_b_fg};
    border: 1px solid {dang_b_bd};
}}

QLabel#Badge[kind="neutral"] {{
    background-color: {neut_b_bg};
    color: {neut_b_fg};
    border: 1px solid {neut_b_bd};
}}

QFrame#Card, QFrame#TweakCard, QFrame#StatCard {{
    background-color: {t.bg_card};
    border: {border_rule};
    border-radius: {card_r}px;
}}

QFrame#TweakCard:hover {{
    border: {card_hover_rule};
}}

QFrame#DetailsBox, QFrame#SubBox {{
    background-color: {sub_box_bg};
    border: {border_rule};
    border-radius: {input_r}px;
}}

QFrame#PreviewCard {{
    background-color: {mix_hex(t.bg_card, t.accent_primary, tint * 0.25)};
    border: {accent_border_rule};
    border-radius: {card_r}px;
}}

QFrame#SwatchCard {{
    background-color: {t.bg_card};
    border: {border_rule};
    border-radius: {card_r}px;
}}

QFrame#SwatchCard:hover {{
    border: {max(1, bw)}px solid {card_hover_border};
}}

QFrame#SwatchCard[selected="true"] {{
    background-color: {swatch_sel_bg};
    border: 2px solid {t.accent_primary};
}}

QPushButton#NavBtn {{
    background-color: transparent;
    color: {t.text_muted};
    border: none;
    border-radius: {nav_r}px;
    padding: {m["nav_v"]}px {m["nav_h"]}px;
    text-align: left;
    font-size: {fs}px;
    font-weight: 600;
}}

QPushButton#NavBtn:hover {{
    background-color: {nav_hover_bg};
    color: {t.text_primary};
}}

QPushButton#NavBtn[active="true"] {{
    background-color: {nav_active_bg};
    color: {nav_active_fg};
    border-left: 3px solid {t.accent_primary};
}}

QPushButton {{
    background-color: {btn_bg};
    color: {t.text_primary};
    border: {f"{bw}px solid {btn_border}" if bw > 0 else "none"};
    border-radius: {btn_r}px;
    padding: {m["btn_v"]}px {m["btn_h"]}px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: {btn_hover_bg};
    border-color: {btn_hover_border};
}}

QPushButton:disabled {{
    background-color: {btn_dis_bg};
    color: {btn_dis_fg};
    border-color: {t.border_color};
}}

QPushButton#PrimaryBtn {{
    background-color: {primary_bg};
    color: {primary_fg};
    border: {f"{max(1, bw)}px solid {primary_border}" if bw > 0 else "none"};
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {primary_hover};
    color: {primary_hover_fg};
}}

QPushButton#SafeBtn {{
    background-color: {safe_bg};
    color: {safe_fg};
    border: {f"{max(1, bw)}px solid {t.safe_color}" if bw > 0 else "none"};
}}

QPushButton#SafeBtn:hover {{
    background-color: {safe_hover};
    color: {contrast_text(safe_hover)};
}}

QPushButton#DangerBtn {{
    background-color: {danger_bg};
    color: {danger_fg};
    border: {f"{max(1, bw)}px solid {t.danger_color}" if bw > 0 else "none"};
}}

QPushButton#DangerBtn:hover {{
    background-color: {danger_hover};
    color: {contrast_text(danger_hover)};
}}

QPushButton#WarningBtn {{
    background-color: {warn_bg};
    color: {warn_fg};
    border: {f"{max(1, bw)}px solid {t.caution_color}" if bw > 0 else "none"};
}}

QPushButton#WarningBtn:hover {{
    background-color: {warn_hover};
    color: {contrast_text(warn_hover)};
}}

QPushButton#LinkBtn {{
    background-color: transparent;
    border: none;
    color: {link_fg};
    padding: 2px 4px;
    text-align: left;
    font-weight: 600;
}}

QPushButton#LinkBtn:hover {{
    color: {link_hover};
    text-decoration: underline;
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: {t.bg_canvas};
    width: 10px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: {scroll_handle};
    min-height: 28px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical:hover {{
    background: {scroll_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: {t.bg_canvas};
    height: 10px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background: {scroll_handle};
    min-width: 28px;
    border-radius: 5px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {scroll_hover};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QComboBox, QLineEdit, QPlainTextEdit, QTextEdit {{
    background-color: {t.bg_surface};
    color: {t.text_primary};
    border: {f"{max(1, bw)}px solid {t.border_color}" if bw > 0 else "none"};
    border-radius: {input_r}px;
    padding: 6px 10px;
}}

QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {t.accent_primary};
}}

QComboBox::drop-down {{
    border: none;
    width: 20px;
}}

QComboBox QAbstractItemView {{
    background-color: {t.bg_card};
    color: {t.text_primary};
    selection-background-color: {combo_sel_bg};
    selection-color: {combo_sel_fg};
    border: 1px solid {t.border_color};
}}

QSlider::groove:horizontal {{
    height: 6px;
    background: {mix_hex(t.bg_surface, t.border_color, 0.7)};
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {t.accent_primary};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {t.text_primary};
    border: 2px solid {t.accent_primary};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 8px;
}}

QCheckBox {{
    spacing: 8px;
    color: {sub_text_fg};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: {max(0, min(5, btn_r))}px;
    border: 1px solid {btn_border};
    background-color: {t.bg_surface};
}}

QCheckBox::indicator:checked {{
    background-color: {t.accent_primary};
    border-color: {t.accent_primary};
}}

QTabWidget::pane {{
    border: {border_rule};
    background-color: {t.bg_surface};
    border-radius: {card_r}px;
    padding: 8px;
}}

QTabBar::tab {{
    background-color: {t.bg_card};
    color: {t.text_muted};
    padding: {m["tab_v"]}px {m["tab_h"]}px;
    margin-right: 4px;
    border-top-left-radius: {btn_r}px;
    border-top-right-radius: {btn_r}px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: {tab_sel_bg};
    color: {t.accent_primary};
    border-bottom: 2px solid {t.accent_primary};
}}

QTableWidget {{
    background-color: {t.bg_surface};
    alternate-background-color: {table_alt_bg};
    gridline-color: {t.border_color};
    border: {border_rule};
    border-radius: {input_r}px;
}}

QHeaderView::section {{
    background-color: {header_bg};
    color: {t.text_muted};
    padding: {m["hdr_p"]}px;
    border: none;
    border-bottom: 1px solid {t.border_color};
    font-weight: 700;
}}

QStatusBar {{
    background-color: {t.bg_surface};
    color: {t.text_muted};
    border-top: {border_rule};
}}

QToolTip {{
    background-color: {t.bg_card};
    color: {t.text_primary};
    border: 1px solid {t.accent_primary};
    padding: 4px 8px;
}}
"""


DARK_QSS = build_qss(DEFAULT_THEME)


class ToggleSwitch(QWidget):
    """Smooth custom-painted toggle supporting Pill and Rounded Square styles from active theme."""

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

    def apply_theme(self, _cfg: ThemeConfig | None = None) -> None:
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled() and not self._busy:
            new_state = not self._checked
            self.setChecked(new_state, animate=True)
            self.toggled.emit(new_state)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        cfg = _active_theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        if not self.isEnabled():
            track_color = QColor(mix_hex(cfg.bg_surface, cfg.border_color, 0.5))
            thumb_color = QColor(mix_hex(cfg.text_muted, cfg.bg_canvas, 0.35))
        elif self._checked:
            track_color = QColor(cfg.accent_primary)
            thumb_color = QColor(contrast_text(cfg.accent_primary))
        else:
            track_color = QColor(mix_hex(cfg.bg_card, cfg.border_color, 0.9))
            thumb_color = QColor(mix_hex(cfg.text_muted, cfg.text_primary, 0.55))

        is_square = cfg.toggle_style == "Rounded Square"
        track_radius = 5.0 if is_square else 13.0

        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, self.width(), self.height()), track_radius, track_radius)
        p.fillPath(path, track_color)

        p.setBrush(thumb_color)
        p.setPen(Qt.PenStyle.NoPen)
        if is_square:
            p.drawRoundedRect(QRectF(self._offset, 3.0, 20.0, 20.0), 4.0, 4.0)
        else:
            p.drawEllipse(QRectF(self._offset, 3.0, 20.0, 20.0))


def make_badge(text: str, kind: str = "neutral") -> QLabel:
    """Create a dynamic theme-aware pill badge ('safe', 'caution', 'info', 'danger', 'neutral')."""
    valid_kind = kind if kind in ("safe", "caution", "info", "danger", "neutral") else "neutral"
    lbl = QLabel(text)
    lbl.setObjectName("Badge")
    lbl.setProperty("kind", valid_kind)
    lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return lbl


def make_section_header(title: str, subtitle: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 6, 0, 4)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("SectionTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("SectionSubtitle")
        s.setWordWrap(True)
        lay.addWidget(s)
    return box


class TweakCard(QFrame):
    """Card widget displaying a live-read Windows/Network/GPU tweak with risk badge and toggle."""

    toggled_requested = pyqtSignal(str, bool, object)  # tweak_id, target_enabled, selected_option

    def __init__(self, item: TweakItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self._last_state: TweakState | None = None
        self.setObjectName("TweakCard")

        self._root_lay = QVBoxLayout(self)
        self._root_lay.setContentsMargins(16, 14, 16, 14)
        self._root_lay.setSpacing(8)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)

        self.title_lbl = QLabel(item.name)
        self.title_lbl.setObjectName("CardTitle")
        self.title_lbl.setWordWrap(True)
        header.addWidget(self.title_lbl, 1)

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
        self._root_lay.addLayout(header)

        # Description
        self.desc_lbl = QLabel(item.description)
        self.desc_lbl.setObjectName("MutedText")
        self.desc_lbl.setWordWrap(True)
        self._root_lay.addWidget(self.desc_lbl)

        # Optional inline warning callout
        self.warn_box: QFrame | None = None
        if item.warning:
            self.warn_box = QFrame()
            self.warn_box.setObjectName("TweakWarnBox")
            w_lay = QHBoxLayout(self.warn_box)
            w_lay.setContentsMargins(10, 8, 10, 8)
            w_lbl = QLabel(f"⚠ Warning: {item.warning}")
            w_lbl.setObjectName("WarnBannerText")
            w_lbl.setWordWrap(True)
            w_lbl.setStyleSheet("border: none; background: transparent;")
            w_lay.addWidget(w_lbl, 1)
            self._root_lay.addWidget(self.warn_box)

        # Bottom live status + technical details toggle
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.status_lbl = QLabel("State: Checking...")
        footer.addWidget(self.status_lbl, 1)

        self.details_btn = QPushButton("Details ▾")
        self.details_btn.setObjectName("LinkBtn")
        self.details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_btn.clicked.connect(self._toggle_details)
        footer.addWidget(self.details_btn)
        self._root_lay.addLayout(footer)

        self.details_box = QFrame()
        self.details_box.setObjectName("DetailsBox")
        d_lay = QVBoxLayout(self.details_box)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(6)

        self.what_lbl: QLabel | None = None
        if item.what_it_does:
            self.what_lbl = QLabel()
            self.what_lbl.setTextFormat(Qt.TextFormat.RichText)
            self.what_lbl.setWordWrap(True)
            self.what_lbl.setStyleSheet("border: none; background: transparent;")
            d_lay.addWidget(self.what_lbl)

        self.ex_lbl: QLabel | None = None
        if item.example:
            self.ex_lbl = QLabel()
            self.ex_lbl.setTextFormat(Qt.TextFormat.RichText)
            self.ex_lbl.setWordWrap(True)
            self.ex_lbl.setStyleSheet("border: none; background: transparent;")
            d_lay.addWidget(self.ex_lbl)

        self.tech_lbl = QLabel()
        self.tech_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.tech_lbl.setWordWrap(True)
        self.tech_lbl.setStyleSheet("border: none; background: transparent;")
        d_lay.addWidget(self.tech_lbl)

        self.details_box.setVisible(False)
        self._root_lay.addWidget(self.details_box)

        self.apply_theme(_active_theme)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or _active_theme
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["card_h"], m["card_v"], m["card_h"], m["card_v"])
        self._root_lay.setSpacing(m["card_gap"])

        body_fg = mix_hex(t.text_muted, t.text_primary, 0.55)
        sub_fg = t.text_muted
        mono_fg = mix_hex(t.text_muted, t.bg_card, 0.18)

        if self.what_lbl is not None:
            self.what_lbl.setText(
                f"<b style='color:{t.accent_secondary};'>What it does:</b> "
                f"<span style='color:{t.text_primary};'>{html.escape(self.item.what_it_does)}</span>"
            )
        if self.ex_lbl is not None:
            self.ex_lbl.setText(
                f"<b style='color:{status_color('safe', t)};'>Example:</b> "
                f"<span style='color:{body_fg};'>{html.escape(self.item.example)}</span>"
            )
        self.tech_lbl.setText(
            f"<b style='color:{sub_fg}; font-family: \"{t.font_family}\", sans-serif;'>Under the hood:</b> "
            f"<span style='color:{mono_fg}; font-family: Consolas, monospace;'>{html.escape(self.item.technical_details)}</span>"
        )

        self._refresh_status_style(t)
        self.switch.apply_theme(t)

    def _refresh_status_style(self, t: ThemeConfig) -> None:
        if self._last_state is None:
            col = t.accent_secondary
        elif self._last_state.error:
            col = status_color("caution", t)
        elif self._last_state.enabled:
            col = status_color("safe", t)
        else:
            col = t.text_muted
        self.status_lbl.setStyleSheet(
            f"color: {col}; font-size: {max(10, t.font_size - 1)}px; font-weight: 600;"
        )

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
        self._last_state = state
        self.switch.blockSignals(True)
        self.switch.setChecked(state.enabled, animate=False)
        self.switch.blockSignals(False)

        if self.option_combo and state.selected_option and state.selected_option in self.item.options:
            self.option_combo.blockSignals(True)
            self.option_combo.setCurrentText(state.selected_option)
            self.option_combo.blockSignals(False)

        if state.error:
            self.status_lbl.setText(f"State: {state.status_text} ({state.error})")
        else:
            self.status_lbl.setText(f"State: {state.status_text}")
        self._refresh_status_style(_active_theme)
