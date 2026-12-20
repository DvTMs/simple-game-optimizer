"""BIOS & Firmware page: real hardware/firmware status, brand-aware BIOS guides, checklist, and UEFI reboot."""

from __future__ import annotations

import html

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.bios_module import (
    SUPPORTED_BRANDS,
    BiosInspector,
    BiosSettingGuide,
    BiosSystemInfo,
)
from core.gpu_module import RebarStatus
from core.theme_manager import ThemeConfig, mix_hex
from ui.theme import (
    density_metrics,
    get_active_theme,
    make_badge,
    make_section_header,
    status_color,
)


class BiosSettingCard(QFrame):
    """Card presenting a BIOS/firmware recommendation with brand-specific path and live detection."""

    checklist_toggled = pyqtSignal(str, bool)

    def __init__(self, guide: BiosSettingGuide, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.guide = guide
        self._brand = "Generic"
        self._live_text = (
            "Detected: Checking..." if guide.live_status_key else "Firmware Setting (Verify inside BIOS)"
        )
        self._live_kind = "muted"
        self.setObjectName("TweakCard")

        self._root_lay = QVBoxLayout(self)
        self._root_lay.setContentsMargins(16, 14, 16, 14)
        self._root_lay.setSpacing(8)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)

        title_lbl = QLabel(guide.name)
        title_lbl.setObjectName("CardTitle")
        title_lbl.setWordWrap(True)
        header.addWidget(title_lbl, 1)

        header.addWidget(make_badge(guide.risk.upper(), "safe" if guide.risk == "Safe" else "caution"))
        header.addWidget(make_badge(guide.impact.upper(), "info"))
        header.addWidget(make_badge(f"Target: {guide.recommended_value}", "neutral"))

        self.chk_verified = QCheckBox("Verified in BIOS")
        self.chk_verified.setChecked(checked)
        self.chk_verified.toggled.connect(lambda val: self.checklist_toggled.emit(self.guide.id, val))
        header.addWidget(self.chk_verified)
        self._root_lay.addLayout(header)

        # Summary
        desc = QLabel(guide.summary)
        desc.setObjectName("MutedText")
        desc.setWordWrap(True)
        self._root_lay.addWidget(desc)

        # Footer: live detected state + Details toggle
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.live_lbl = QLabel(self._live_text)
        footer.addWidget(self.live_lbl, 1)

        self.details_btn = QPushButton("Details ▾")
        self.details_btn.setObjectName("LinkBtn")
        self.details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_btn.clicked.connect(self._toggle_details)
        footer.addWidget(self.details_btn)
        self._root_lay.addLayout(footer)

        # Collapsible Details Box
        self.details_box = QFrame()
        self.details_box.setObjectName("DetailsBox")
        d_lay = QVBoxLayout(self.details_box)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(6)

        self.what_lbl = QLabel()
        self.what_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.what_lbl.setWordWrap(True)
        self.what_lbl.setStyleSheet("border: none; background: transparent;")
        d_lay.addWidget(self.what_lbl)

        self.ex_lbl = QLabel()
        self.ex_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.ex_lbl.setWordWrap(True)
        self.ex_lbl.setStyleSheet("border: none; background: transparent;")
        d_lay.addWidget(self.ex_lbl)

        self.path_lbl = QLabel()
        self.path_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.path_lbl.setWordWrap(True)
        self.path_lbl.setStyleSheet("border: none; background: transparent;")
        d_lay.addWidget(self.path_lbl)

        self.details_box.setVisible(False)
        self._root_lay.addWidget(self.details_box)
        self.apply_theme(get_active_theme())

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["card_h"], m["card_v"], m["card_h"], m["card_v"])
        self._root_lay.setSpacing(m["card_gap"])
        body_fg = mix_hex(t.text_muted, t.text_primary, 0.55)
        self.what_lbl.setText(
            f"<b style='color:{t.accent_secondary};'>What it does:</b> "
            f"<span style='color:{t.text_primary};'>{html.escape(self.guide.what_it_does)}</span>"
        )
        self.ex_lbl.setText(
            f"<b style='color:{status_color('safe', t)};'>Example:</b> "
            f"<span style='color:{body_fg};'>{html.escape(self.guide.example)}</span>"
        )
        self.set_brand(self._brand, t)
        self._refresh_live_style(t)

    def _refresh_live_style(self, t: ThemeConfig) -> None:
        col = status_color(self._live_kind, t)
        self.live_lbl.setStyleSheet(
            f"color: {col}; font-size: {max(10, t.font_size - 1)}px; font-weight: 600;"
        )

    def _toggle_details(self) -> None:
        visible = not self.details_box.isVisible()
        self.details_box.setVisible(visible)
        self.details_btn.setText("Details ▴" if visible else "Details ▾")

    def set_brand(self, brand: str, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        self._brand = brand
        path_txt = self.guide.vendor_paths.get(brand) or self.guide.vendor_paths.get("Generic", "")
        self.path_lbl.setText(
            f"<b style='color:{status_color('caution', t)}; font-family: \"{t.font_family}\", sans-serif;'>"
            f"Where to find it ({html.escape(brand)} BIOS):</b> "
            f"<span style='color:{t.text_muted}; font-family: Consolas, monospace;'>{html.escape(path_txt)}</span>"
        )

    def set_live_status(self, text: str, kind: str = "muted") -> None:
        self._live_text = f"Detected: {text}"
        self._live_kind = kind
        self.live_lbl.setText(self._live_text)
        self._refresh_live_style(get_active_theme())


class BiosPage(QScrollArea):
    """Dedicated page for BIOS/UEFI firmware diagnostics, brand-specific gaming guides, and UEFI reboot."""

    refresh_requested = pyqtSignal()
    reboot_uefi_requested = pyqtSignal()
    checklist_changed = pyqtSignal(str, bool)

    def __init__(self, inspector: BiosInspector, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.inspector = inspector
        self.cards: dict[str, BiosSettingCard] = {}

        self.setWidgetResizable(True)
        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(14)
        lay = self._root_lay

        # Firmware & Hardware Summary Banner
        banner = QFrame()
        banner.setObjectName("Card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(18, 16, 18, 16)
        b_lay.setSpacing(14)

        left = QVBoxLayout()
        self.board_title_lbl = QLabel("Detecting Motherboard & Firmware...")
        self.board_title_lbl.setObjectName("HeroTitle")
        left.addWidget(self.board_title_lbl)

        self.board_sub_lbl = QLabel("Reading SMBIOS registry & UEFI state...")
        self.board_sub_lbl.setWordWrap(True)
        self.board_sub_lbl.setObjectName("SubText")
        left.addWidget(self.board_sub_lbl)

        self.badge_row = QHBoxLayout()
        self.badge_row.setSpacing(8)
        left.addLayout(self.badge_row)

        note_lbl = QLabel(
            "BIOS settings live in motherboard firmware rather than Windows, so they must be changed inside BIOS/UEFI. "
            "Use the live readouts below to see what is already active and follow the exact menu path for your board."
        )
        note_lbl.setWordWrap(True)
        note_lbl.setObjectName("MutedText")
        left.addWidget(note_lbl)
        b_lay.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)

        ref_btn = QPushButton("Refresh Hardware Info")
        ref_btn.clicked.connect(self.refresh_requested.emit)
        right.addWidget(ref_btn)

        reboot_btn = QPushButton("Reboot to UEFI / BIOS")
        reboot_btn.setObjectName("WarningBtn")
        reboot_btn.clicked.connect(self.reboot_uefi_requested.emit)
        right.addWidget(reboot_btn)
        b_lay.addLayout(right)
        lay.addWidget(banner)

        # Brand Selector Row
        brand_row = QHBoxLayout()
        brand_row.addWidget(QLabel("Motherboard BIOS Menu Style:"))
        self.brand_combo = QComboBox()
        self.brand_combo.addItems(list(SUPPORTED_BRANDS))
        self.brand_combo.setMinimumWidth(160)
        self.brand_combo.currentTextChanged.connect(self._on_brand_changed)
        brand_row.addWidget(self.brand_combo)

        self.hotkey_lbl = QLabel("BIOS Key: Del, F2, or F10")
        self.hotkey_lbl.setObjectName("AccentText")
        self.hotkey_lbl.setContentsMargins(8, 0, 0, 0)
        brand_row.addWidget(self.hotkey_lbl)
        brand_row.addStretch(1)
        lay.addLayout(brand_row)

        # Grouped BIOS Guides
        saved_checks = self.inspector.load_checklist()
        guides = self.inspector.get_bios_guides()
        categories = [
            ("Memory & PCIe", "High-impact memory bandwidth and GPU PCIe aperture settings."),
            ("CPU & Performance", "CPU sustained boost, C-state latency tuning, and hardware virtualization."),
            ("Security & Anti-Cheat", "Firmware requirements for Windows 11, Valorant (Vanguard), and FACEIT."),
            ("Boot & Cooling", "UEFI/CSM compatibility and sustained thermal fan curves."),
        ]
        for cat_name, cat_desc in categories:
            lay.addWidget(make_section_header(cat_name, cat_desc))
            for guide in guides:
                if guide.category == cat_name:
                    card = BiosSettingCard(guide, checked=saved_checks.get(guide.id, False))
                    card.checklist_toggled.connect(self.checklist_changed.emit)
                    self.cards[guide.id] = card
                    lay.addWidget(card)

        lay.addStretch(1)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"])
        for card in self.cards.values():
            card.apply_theme(t)

    def _on_brand_changed(self, brand: str) -> None:
        for card in self.cards.values():
            card.set_brand(brand)

    def update_bios_info(self, info: BiosSystemInfo, rebar: RebarStatus) -> None:
        self.board_title_lbl.setText(f"{info.board_manufacturer} — {info.board_product}")
        self.board_sub_lbl.setText(
            f"BIOS: {info.bios_vendor} | Version: {info.bios_version} ({info.bios_release_date})\n"
            f"Memory: {info.ram_summary}"
        )
        self.hotkey_lbl.setText(f"BIOS Entry Key: {info.bios_key_hint}")

        self.brand_combo.blockSignals(True)
        if info.detected_brand in SUPPORTED_BRANDS:
            self.brand_combo.setCurrentText(info.detected_brand)
        self.brand_combo.blockSignals(False)
        self._on_brand_changed(self.brand_combo.currentText())

        while self.badge_row.count():
            item = self.badge_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        boot_kind = "safe" if info.boot_mode == "UEFI" else ("caution" if "Legacy" in info.boot_mode else "neutral")
        sb_kind = "safe" if info.secure_boot == "Enabled" else ("caution" if info.secure_boot == "Disabled" else "neutral")
        rebar_kind = "safe" if rebar.status == "Enabled" else ("danger" if rebar.status == "Disabled" else "neutral")
        tpm_kind = "safe" if "Ready" in info.tpm_status else ("caution" if "Disabled" in info.tpm_status else "neutral")

        self.badge_row.addWidget(make_badge(f"Boot: {info.boot_mode}", boot_kind))
        self.badge_row.addWidget(make_badge(f"Secure Boot: {info.secure_boot}", sb_kind))
        self.badge_row.addWidget(make_badge(f"ReBAR / SAM: {rebar.status}", rebar_kind))
        self.badge_row.addWidget(make_badge(f"TPM 2.0: {info.tpm_status}", tpm_kind))
        self.badge_row.addStretch(1)

        # Update per-card live status lines
        if "bios_xmp_expo" in self.cards:
            kind = "caution" if info.ram_xmp_warning else ("safe" if info.ram_mhz > 0 else "muted")
            self.cards["bios_xmp_expo"].set_live_status(info.ram_summary, kind)

        if "bios_rebar_sam" in self.cards:
            kind = "safe" if rebar.status == "Enabled" else ("danger" if rebar.status == "Disabled" else "muted")
            self.cards["bios_rebar_sam"].set_live_status(f"{rebar.status} — {rebar.detail}", kind)

        if "bios_virtualization" in self.cards:
            kind = "safe" if info.virtualization_status == "Enabled" else "muted"
            self.cards["bios_virtualization"].set_live_status(info.virtualization_status, kind)

        if "bios_secure_boot" in self.cards:
            kind = "safe" if info.secure_boot == "Enabled" else ("caution" if info.secure_boot == "Disabled" else "muted")
            self.cards["bios_secure_boot"].set_live_status(info.secure_boot, kind)

        if "bios_tpm" in self.cards:
            kind = "safe" if "Ready" in info.tpm_status else "muted"
            self.cards["bios_tpm"].set_live_status(info.tpm_status, kind)

        if "bios_csm" in self.cards:
            if info.boot_mode == "UEFI":
                self.cards["bios_csm"].set_live_status("UEFI Mode Active (CSM Disabled or Inactive)", "safe")
            elif "Legacy" in info.boot_mode:
                self.cards["bios_csm"].set_live_status("Legacy (CSM) Active — convert disk to GPT before disabling CSM!", "caution")
            else:
                self.cards["bios_csm"].set_live_status("Unknown", "muted")
