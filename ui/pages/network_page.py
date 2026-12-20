"""Network & Latency page: active NIC summary, EEE/Nagle tweaks, DNS flush & presets."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.network_tweaks import DNS_PRESETS, NetworkAdapter, NetworkManager
from core.theme_manager import ThemeConfig
from core.tweak_registry import TweakManager, TweakState
from ui.theme import TweakCard, density_metrics, get_active_theme, make_section_header


class NetworkPage(QScrollArea):
    """Configures NIC power saving, Nagle's Algorithm, DNS flush, and low-latency DNS."""

    tweak_requested = pyqtSignal(str, bool, object)
    flush_dns_requested = pyqtSignal()
    apply_dns_requested = pyqtSignal(str, str)    # adapter_name, preset_key
    restore_dns_requested = pyqtSignal(str)       # adapter_name
    refresh_adapters_requested = pyqtSignal()

    def __init__(
        self,
        manager: TweakManager,
        network_manager: NetworkManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.network_manager = network_manager
        self.cards: dict[str, TweakCard] = {}

        self.setWidgetResizable(True)
        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(14)
        lay = self._root_lay

        lay.addWidget(
            make_section_header(
                "Active Network Adapter(s)",
                "Detects active Ethernet / Wi-Fi interfaces and applies optimizations only to live adapters.",
            )
        )

        nic_card = QFrame()
        nic_card.setObjectName("Card")
        n_lay = QVBoxLayout(nic_card)
        n_lay.setContentsMargins(16, 14, 16, 14)
        n_lay.setSpacing(8)

        top_row = QHBoxLayout()
        self.nic_summary_lbl = QLabel("Detecting active network adapters...")
        self.nic_summary_lbl.setWordWrap(True)
        self.nic_summary_lbl.setObjectName("SubText")
        top_row.addWidget(self.nic_summary_lbl, 1)

        ref_btn = QPushButton("Refresh Adapters")
        ref_btn.clicked.connect(self.refresh_adapters_requested.emit)
        top_row.addWidget(ref_btn)
        n_lay.addLayout(top_row)
        lay.addWidget(nic_card)

        # Network tweaks (EEE & Nagle)
        lay.addWidget(
            make_section_header(
                "Adapter Power & TCP/IP Latency Tweaks",
                "Eliminates NIC sleep wake-up delays and TCP packet bundling.",
            )
        )
        for item in self.manager.by_category("Network"):
            card = TweakCard(item)
            card.toggled_requested.connect(self.tweak_requested.emit)
            self.cards[item.id] = card
            lay.addWidget(card)

        # DNS Tools Card
        lay.addWidget(
            make_section_header(
                "DNS Cache & Low-Latency DNS Switcher",
                "Flush stale DNS records or switch your active adapter to Cloudflare, Google, or Quad9 (original DNS is backed up).",
            )
        )
        dns_card = QFrame()
        dns_card.setObjectName("Card")
        d_lay = QVBoxLayout(dns_card)
        d_lay.setContentsMargins(16, 14, 16, 14)
        d_lay.setSpacing(12)

        sel_row = QHBoxLayout()
        sel_row.addWidget(QLabel("Target Adapter:"))
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(220)
        sel_row.addWidget(self.adapter_combo)
        sel_row.addStretch(1)

        flush_btn = QPushButton("Flush DNS Cache")
        flush_btn.setObjectName("PrimaryBtn")
        flush_btn.clicked.connect(self.flush_dns_requested.emit)
        sel_row.addWidget(flush_btn)
        d_lay.addLayout(sel_row)

        preset_row = QHBoxLayout()
        for key, (label, _) in DNS_PRESETS.items():
            btn = QPushButton(label)
            btn.clicked.connect(
                lambda _c=False, k=key: self.apply_dns_requested.emit(
                    self.adapter_combo.currentText(), k
                )
            )
            preset_row.addWidget(btn)

        restore_dns_btn = QPushButton("Restore Original / DHCP DNS")
        restore_dns_btn.setObjectName("WarningBtn")
        restore_dns_btn.clicked.connect(
            lambda: self.restore_dns_requested.emit(self.adapter_combo.currentText())
        )
        preset_row.addWidget(restore_dns_btn)
        d_lay.addLayout(preset_row)

        lay.addWidget(dns_card)
        lay.addStretch(1)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"])
        for card in self.cards.values():
            card.apply_theme(t)

    def update_adapters(self, adapters: list[NetworkAdapter]) -> None:
        self.adapter_combo.clear()
        if not adapters:
            self.nic_summary_lbl.setText(
                "No active adapters reported (or WMI/CIM is restricted in this environment)."
            )
            return

        lines = []
        for ad in adapters:
            dns_txt = ", ".join(ad.dns_servers) if ad.dns_servers else "Auto / DHCP"
            lines.append(
                f"• {ad.name} ({ad.description}) — Speed: {ad.link_speed} | DNS: {dns_txt} | GUID: {ad.guid or 'N/A'}"
            )
            self.adapter_combo.addItem(ad.name)
        self.nic_summary_lbl.setText("\n".join(lines))

    def update_tweak_states(self, states: dict[str, TweakState]) -> None:
        for tid, card in self.cards.items():
            if tid in states:
                card.update_state(states[tid])
