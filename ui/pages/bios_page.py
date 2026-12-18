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
from ui.theme import make_badge, make_section_header


class BiosSettingCard(QFrame):
    """Card presenting a BIOS/firmware recommendation with brand-specific path and live detection."""

    checklist_toggled = pyqtSignal(str, bool)

    def __init__(self, guide: BiosSettingGuide, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.guide = guide
        self._brand = "Generic"
        self.setObjectName("TweakCard")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        # Header row
        header = QHBoxLayout()
        header.setSpacing(8)

        title_lbl = QLabel(guide.name)
        title_lbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        title_lbl.setStyleSheet("color: #F1F5F9;")
        title_lbl.setWordWrap(True)
        header.addWidget(title_lbl, 1)

        header.addWidget(make_badge(guide.risk.upper(), "safe" if guide.risk == "Safe" else "caution"))
        header.addWidget(make_badge(guide.impact.upper(), "info"))
        header.addWidget(make_badge(f"Target: {guide.recommended_value}", "neutral"))

        self.chk_verified = QCheckBox("Verified in BIOS")
        self.chk_verified.setChecked(checked)
        self.chk_verified.toggled.connect(lambda val: self.checklist_toggled.emit(self.guide.id, val))
        header.addWidget(self.chk_verified)
        root.addLayout(header)

        # Summary
        desc = QLabel(guide.summary)
        desc.setStyleSheet("color: #94A3B8; font-size: 12.5px;")
        desc.setWordWrap(True)
        root.addWidget(desc)

        # Footer: live detected state + Details toggle
        footer = QHBoxLayout()
        footer.setSpacing(10)

        self.live_lbl = QLabel(
            "Detected: Checking..." if guide.live_status_key else "Firmware Setting (Verify inside BIOS)"
        )
        self.live_lbl.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 600;")
        footer.addWidget(self.live_lbl, 1)

        self.details_btn = QPushButton("Details ▾")
        self.details_btn.setObjectName("LinkBtn")
        self.details_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_btn.clicked.connect(self._toggle_details)
        footer.addWidget(self.details_btn)
        root.addLayout(footer)

        # Collapsible Details Box
        self.details_box = QFrame()
        self.details_box.setStyleSheet(
            "background-color: #0B0F17; border: 1px solid #1E293B; border-radius: 6px;"
        )
        d_lay = QVBoxLayout(self.details_box)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(6)

        what_lbl = QLabel(
            f"<b style='color:#38BDF8;'>What it does:</b> "
            f"<span style='color:#E2E8F0;'>{html.escape(guide.what_it_does)}</span>"
        )
        what_lbl.setTextFormat(Qt.TextFormat.RichText)
        what_lbl.setWordWrap(True)
        what_lbl.setStyleSheet("border: none; background: transparent; font-size: 12px;")
        d_lay.addWidget(what_lbl)

        ex_lbl = QLabel(
            f"<b style='color:#34D399;'>Example:</b> "
            f"<span style='color:#CBD5E1;'>{html.escape(guide.example)}</span>"
        )
        ex_lbl.setTextFormat(Qt.TextFormat.RichText)
        ex_lbl.setWordWrap(True)
        ex_lbl.setStyleSheet("border: none; background: transparent; font-size: 12px;")
        d_lay.addWidget(ex_lbl)

        self.path_lbl = QLabel()
        self.path_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.path_lbl.setWordWrap(True)
        self.path_lbl.setStyleSheet("border: none; background: transparent; font-size: 11.5px;")
        d_lay.addWidget(self.path_lbl)
        self.set_brand("Generic")

        self.details_box.setVisible(False)
        root.addWidget(self.details_box)

    def _toggle_details(self) -> None:
        visible = not self.details_box.isVisible()
        self.details_box.setVisible(visible)
        self.details_btn.setText("Details ▴" if visible else "Details ▾")

    def set_brand(self, brand: str) -> None:
        self._brand = brand
        path_txt = self.guide.vendor_paths.get(brand) or self.guide.vendor_paths.get("Generic", "")
        self.path_lbl.setText(
            f"<b style='color:#FBBF24; font-family: \"Segoe UI\", sans-serif;'>"
            f"Where to find it ({html.escape(brand)} BIOS):</b> "
            f"<span style='color:#94A3B8; font-family: Consolas, monospace;'>{html.escape(path_txt)}</span>"
        )

    def set_live_status(self, text: str, color: str = "#94A3B8") -> None:
        self.live_lbl.setText(f"Detected: {text}")
        self.live_lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 600;")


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
        lay = QVBoxLayout(container)
        lay.setContentsMargins(24, 20, 24, 24)
        lay.setSpacing(14)

        # Firmware & Hardware Summary Banner
        banner = QFrame()
        banner.setObjectName("Card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(18, 16, 18, 16)
        b_lay.setSpacing(14)

        left = QVBoxLayout()
        self.board_title_lbl = QLabel("Detecting Motherboard & Firmware...")
        self.board_title_lbl.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        self.board_title_lbl.setStyleSheet("color: #00E5FF;")
        left.addWidget(self.board_title_lbl)

        self.board_sub_lbl = QLabel("Reading SMBIOS registry & UEFI state...")
        self.board_sub_lbl.setWordWrap(True)
        self.board_sub_lbl.setStyleSheet("color: #CBD5E1; font-size: 12.5px;")
        left.addWidget(self.board_sub_lbl)

        self.badge_row = QHBoxLayout()
        self.badge_row.setSpacing(8)
        left.addLayout(self.badge_row)

        note_lbl = QLabel(
            "BIOS settings live in motherboard firmware rather than Windows, so they must be changed inside BIOS/UEFI. "
            "Use the live readouts below to see what is already active and follow the exact menu path for your board."
        )
        note_lbl.setWordWrap(True)
        note_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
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
        self.hotkey_lbl.setStyleSheet("color: #38BDF8; font-weight: 600; margin-left: 8px;")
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
            color = "#FBBF24" if info.ram_xmp_warning else ("#34D399" if info.ram_mhz > 0 else "#94A3B8")
            self.cards["bios_xmp_expo"].set_live_status(info.ram_summary, color)

        if "bios_rebar_sam" in self.cards:
            color = "#34D399" if rebar.status == "Enabled" else ("#F87171" if rebar.status == "Disabled" else "#94A3B8")
            self.cards["bios_rebar_sam"].set_live_status(f"{rebar.status} — {rebar.detail}", color)

        if "bios_virtualization" in self.cards:
            color = "#34D399" if info.virtualization_status == "Enabled" else "#94A3B8"
            self.cards["bios_virtualization"].set_live_status(info.virtualization_status, color)

        if "bios_secure_boot" in self.cards:
            color = "#34D399" if info.secure_boot == "Enabled" else ("#FBBF24" if info.secure_boot == "Disabled" else "#94A3B8")
            self.cards["bios_secure_boot"].set_live_status(info.secure_boot, color)

        if "bios_tpm" in self.cards:
            color = "#34D399" if "Ready" in info.tpm_status else "#94A3B8"
            self.cards["bios_tpm"].set_live_status(info.tpm_status, color)

        if "bios_csm" in self.cards:
            if info.boot_mode == "UEFI":
                self.cards["bios_csm"].set_live_status("UEFI Mode Active (CSM Disabled or Inactive)", "#34D399")
            elif "Legacy" in info.boot_mode:
                self.cards["bios_csm"].set_live_status("Legacy (CSM) Active — convert disk to GPT before disabling CSM!", "#FBBF24")
            else:
                self.cards["bios_csm"].set_live_status("Unknown", "#94A3B8")
