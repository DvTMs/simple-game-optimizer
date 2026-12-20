"""Dedicated GPU Optimization page: auto-detects NVIDIA / AMD, displays ReBAR/SAM & vendor tweaks."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.gpu_module import GpuInfo, RebarStatus
from core.theme_manager import ThemeConfig
from core.tweak_registry import TweakManager, TweakState
from ui.theme import TweakCard, density_metrics, get_active_theme, make_badge, make_section_header


class GpuPage(QScrollArea):
    """Auto-detects GPU vendor and presents NVIDIA or AMD Radeon optimization controls."""

    tweak_requested = pyqtSignal(str, bool, object)
    clear_nv_cache_requested = pyqtSignal()
    clear_amd_cache_requested = pyqtSignal()
    open_nvcleanstall_requested = pyqtSignal()
    refresh_gpu_requested = pyqtSignal()

    def __init__(self, manager: TweakManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.cards: dict[str, TweakCard] = {}

        self.setWidgetResizable(True)
        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(14)
        lay = self._root_lay

        # Detected GPU + ReBAR Banner
        banner = QFrame()
        banner.setObjectName("Card")
        b_lay = QHBoxLayout(banner)
        b_lay.setContentsMargins(18, 16, 18, 16)
        b_lay.setSpacing(14)

        info_col = QVBoxLayout()
        self.gpu_title_lbl = QLabel("Detecting Graphics Adapter...")
        self.gpu_title_lbl.setObjectName("HeroTitle")
        info_col.addWidget(self.gpu_title_lbl)

        self.gpu_sub_lbl = QLabel("Querying WMI / Display Registry...")
        self.gpu_sub_lbl.setObjectName("MutedText")
        self.gpu_sub_lbl.setWordWrap(True)
        info_col.addWidget(self.gpu_sub_lbl)
        b_lay.addLayout(info_col, 1)

        right_col = QVBoxLayout()
        self.rebar_badge_holder = QHBoxLayout()
        right_col.addLayout(self.rebar_badge_holder)
        ref_btn = QPushButton("Re-Detect GPU")
        ref_btn.clicked.connect(self.refresh_gpu_requested.emit)
        right_col.addWidget(ref_btn)
        b_lay.addLayout(right_col)
        lay.addWidget(banner)

        # Vendor Switcher Bar (auto-selected on detection)
        switch_row = QHBoxLayout()
        switch_row.addWidget(QLabel("Vendor Module:"))
        self.nv_tab_btn = QPushButton("NVIDIA GeForce")
        self.amd_tab_btn = QPushButton("AMD Radeon")
        self.nv_tab_btn.clicked.connect(lambda: self.select_vendor_tab("NVIDIA"))
        self.amd_tab_btn.clicked.connect(lambda: self.select_vendor_tab("AMD"))
        switch_row.addWidget(self.nv_tab_btn)
        switch_row.addWidget(self.amd_tab_btn)
        switch_row.addStretch(1)
        lay.addLayout(switch_row)

        self.vendor_stack = QStackedWidget()
        self.vendor_stack.addWidget(self._build_nvidia_panel())
        self.vendor_stack.addWidget(self._build_amd_panel())
        lay.addWidget(self.vendor_stack)
        lay.addStretch(1)

    def _build_nvidia_panel(self) -> QWidget:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(
            make_section_header(
                "NVIDIA Driver & Latency Optimization",
                "Uses NVIDIA DRS (nvapi64.dll) base profile settings and task/service management — zero game-file edits.",
            )
        )
        for item in self.manager.by_category("GPU"):
            if item.gpu_vendor == "NVIDIA":
                card = TweakCard(item)
                card.toggled_requested.connect(self.tweak_requested.emit)
                self.cards[item.id] = card
                lay.addWidget(card)

        # Tools card
        tools = QFrame()
        tools.setObjectName("Card")
        t_lay = QHBoxLayout(tools)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.setSpacing(12)

        t_lay.addWidget(QLabel("NVIDIA Maintenance & Clean Install:"), 1)

        clean_cache_btn = QPushButton("Clear NVIDIA Shader Cache")
        clean_cache_btn.clicked.connect(self.clear_nv_cache_requested.emit)
        t_lay.addWidget(clean_cache_btn)

        nvclean_btn = QPushButton("NVCleanstall & DDU Clean Driver Guide")
        nvclean_btn.setObjectName("PrimaryBtn")
        nvclean_btn.clicked.connect(self.open_nvcleanstall_requested.emit)
        t_lay.addWidget(nvclean_btn)

        lay.addWidget(tools)
        return panel

    def _build_amd_panel(self) -> QWidget:
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(
            make_section_header(
                "AMD Radeon Optimization",
                "Configures Radeon Anti-Lag, Surface Format Optimization, ULPS, Chill, and Boost directly via Display Class Registry.",
            )
        )
        for item in self.manager.by_category("GPU"):
            if item.gpu_vendor == "AMD":
                card = TweakCard(item)
                card.toggled_requested.connect(self.tweak_requested.emit)
                self.cards[item.id] = card
                lay.addWidget(card)

        tools = QFrame()
        tools.setObjectName("Card")
        t_lay = QHBoxLayout(tools)
        t_lay.setContentsMargins(16, 14, 16, 14)
        t_lay.addWidget(QLabel("AMD Shader Cache Maintenance (rebuilt cleanly on next launch):"), 1)
        clean_btn = QPushButton("Reset / Clear AMD Shader Cache")
        clean_btn.setObjectName("PrimaryBtn")
        clean_btn.clicked.connect(self.clear_amd_cache_requested.emit)
        t_lay.addWidget(clean_btn)
        lay.addWidget(tools)
        return panel

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"])
        for card in self.cards.values():
            card.apply_theme(t)

    def select_vendor_tab(self, vendor: str) -> None:
        is_amd = vendor == "AMD"
        self.vendor_stack.setCurrentIndex(1 if is_amd else 0)
        self.nv_tab_btn.setObjectName("" if is_amd else "PrimaryBtn")
        self.amd_tab_btn.setObjectName("PrimaryBtn" if is_amd else "")
        self.nv_tab_btn.style().unpolish(self.nv_tab_btn)
        self.nv_tab_btn.style().polish(self.nv_tab_btn)
        self.amd_tab_btn.style().unpolish(self.amd_tab_btn)
        self.amd_tab_btn.style().polish(self.amd_tab_btn)

    def update_gpu_info(
        self, all_gpus: list[GpuInfo], primary: GpuInfo | None, rebar: RebarStatus
    ) -> None:
        while self.rebar_badge_holder.count():
            w = self.rebar_badge_holder.takeAt(0).widget()
            if w:
                w.deleteLater()

        if primary:
            vram_str = f" ({primary.vram_mb} MB VRAM)" if primary.vram_mb else ""
            self.gpu_title_lbl.setText(f"{primary.name}{vram_str}")
            all_names = ", ".join(g.name for g in all_gpus)
            self.gpu_sub_lbl.setText(
                f"Detected Vendor: {primary.vendor} | Driver: {primary.driver_version}\n"
                f"ReBAR / SAM: {rebar.detail}\nAll Display Adapters: {all_names}"
            )
            if primary.vendor in ("NVIDIA", "AMD"):
                self.select_vendor_tab(primary.vendor)
            else:
                self.select_vendor_tab("NVIDIA")
        else:
            self.gpu_title_lbl.setText("No Dedicated GPU Detected")
            self.gpu_sub_lbl.setText(rebar.detail)
            self.select_vendor_tab("NVIDIA")

        badge_kind = "safe" if rebar.status == "Enabled" else ("danger" if rebar.status == "Disabled" else "neutral")
        self.rebar_badge_holder.addWidget(make_badge(f"ReBAR / SAM: {rebar.status.upper()}", badge_kind))

    def update_tweak_states(self, states: dict[str, TweakState]) -> None:
        for tid, card in self.cards.items():
            if tid in states:
                card.update_state(states[tid])
