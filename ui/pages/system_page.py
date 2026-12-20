"""Core Windows System Tweaks, Startup Bloatware Manager, and One-Click Cleanup page."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.cleanup_manager import CleanupManager, CleanupReport, ScanInfo, format_bytes
from core.system_tweaks import StartupEntry, StartupManager
from core.theme_manager import ThemeConfig
from core.tweak_registry import TweakManager, TweakState
from ui.theme import TweakCard, density_metrics, get_active_theme, make_section_header


class SystemPage(QScrollArea):
    """Houses Power/CPU, Game Mode/VBS, Debloat tweaks, Startup Manager, and Cleanup."""

    tweak_requested = pyqtSignal(str, bool, object)
    cleanup_scan_requested = pyqtSignal(list)
    cleanup_run_requested = pyqtSignal(list)
    startup_toggle_requested = pyqtSignal(object, bool)
    startup_refresh_requested = pyqtSignal()

    def __init__(
        self,
        manager: TweakManager,
        startup_manager: StartupManager,
        cleanup_manager: CleanupManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.manager = manager
        self.startup_manager = startup_manager
        self.cleanup_manager = cleanup_manager
        self.cards: dict[str, TweakCard] = {}
        self._cleanup_checks: dict[str, QCheckBox] = {}
        self._cleanup_size_labels: dict[str, QLabel] = {}
        self._startup_entries: list[StartupEntry] = []

        self.setWidgetResizable(True)
        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(14)
        lay = self._root_lay

        # Group System tweaks by subcategory
        subgroups = [
            (
                "Power & CPU Scheduling",
                "Maximize sustained CPU clock speeds, unpark cores, and prioritize foreground game threads.",
            ),
            (
                "Game Mode & Virtualization",
                "Configure Windows Game Mode, HAGS, and Core Isolation / VBS hypervisor overhead.",
            ),
            (
                "Debloat & Input Latency",
                "Remove GameDVR capture overhead, Sticky Keys popups, transparency blur, and background UWP apps.",
            ),
        ]

        sys_tweaks = self.manager.by_category("System")
        for sub_name, sub_desc in subgroups:
            lay.addWidget(make_section_header(sub_name, sub_desc))
            for item in sys_tweaks:
                if item.subcategory == sub_name:
                    card = TweakCard(item)
                    card.toggled_requested.connect(self.tweak_requested.emit)
                    self.cards[item.id] = card
                    lay.addWidget(card)

        # One-Click Cleanup Card
        lay.addWidget(
            make_section_header(
                "One-Click Cache & Shader Cleanup",
                "Safely clears Windows Temp, Prefetch, Recycle Bin, and stale DirectX Shader Cache (in-use files are skipped).",
            )
        )
        clean_card = QFrame()
        clean_card.setObjectName("Card")
        c_lay = QVBoxLayout(clean_card)
        c_lay.setContentsMargins(16, 14, 16, 14)
        c_lay.setSpacing(10)

        for target in self.cleanup_manager.get_targets():
            row = QHBoxLayout()
            chk = QCheckBox(f"{target.name} — {target.description}")
            chk.setChecked(True)
            size_lbl = QLabel("Not scanned")
            size_lbl.setObjectName("MutedText")
            size_lbl.setMinimumWidth(140)
            size_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._cleanup_checks[target.id] = chk
            self._cleanup_size_labels[target.id] = size_lbl
            row.addWidget(chk, 1)
            row.addWidget(size_lbl)
            c_lay.addLayout(row)

        btn_row = QHBoxLayout()
        self.clean_status_lbl = QLabel("Click 'Scan' to inspect reclaimable space, or 'Clean Selected' directly.")
        self.clean_status_lbl.setObjectName("AccentText")
        btn_row.addWidget(self.clean_status_lbl, 1)

        scan_btn = QPushButton("Scan Sizes")
        scan_btn.clicked.connect(lambda: self.cleanup_scan_requested.emit(self.selected_cleanup_ids()))
        btn_row.addWidget(scan_btn)

        clean_btn = QPushButton("Clean Selected Now")
        clean_btn.setObjectName("PrimaryBtn")
        clean_btn.clicked.connect(lambda: self.cleanup_run_requested.emit(self.selected_cleanup_ids()))
        btn_row.addWidget(clean_btn)
        c_lay.addLayout(btn_row)
        lay.addWidget(clean_card)

        # Startup Bloatware Manager
        lay.addWidget(
            make_section_header(
                "Startup Bloatware Manager (Reversible)",
                "Disable unnecessary auto-start entries from HKCU / HKLM Run keys. Original commands are backed up for instant restore.",
            )
        )
        startup_card = QFrame()
        startup_card.setObjectName("Card")
        s_lay = QVBoxLayout(startup_card)
        s_lay.setContentsMargins(16, 14, 16, 14)
        s_lay.setSpacing(10)

        top_s = QHBoxLayout()
        top_s.addWidget(QLabel("Detected Windows Run Entries:"))
        top_s.addStretch(1)
        ref_btn = QPushButton("Refresh Startup List")
        ref_btn.clicked.connect(self.startup_refresh_requested.emit)
        top_s.addWidget(ref_btn)
        s_lay.addLayout(top_s)

        self.startup_table = QTableWidget(0, 4)
        self.startup_table.setHorizontalHeaderLabels(["Name", "Scope", "Command", "Action"])
        self.startup_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.startup_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.startup_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.startup_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.startup_table.setMinimumHeight(210)
        self.startup_table.setAlternatingRowColors(True)
        self.startup_table.verticalHeader().setVisible(False)
        s_lay.addWidget(self.startup_table)
        lay.addWidget(startup_card)
        lay.addStretch(1)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"])
        for card in self.cards.values():
            card.apply_theme(t)

    def selected_cleanup_ids(self) -> list[str]:
        return [tid for tid, chk in self._cleanup_checks.items() if chk.isChecked()]

    def update_tweak_states(self, states: dict[str, TweakState]) -> None:
        for tid, card in self.cards.items():
            if tid in states:
                card.update_state(states[tid])

    def update_scan_results(self, results: dict[str, ScanInfo]) -> None:
        total_bytes = 0
        total_files = 0
        for tid, info in results.items():
            lbl = self._cleanup_size_labels.get(tid)
            if not lbl:
                continue
            if info.note:
                lbl.setText(info.note)
            else:
                lbl.setText(f"{format_bytes(info.bytes_total)} ({info.files} files)")
                total_bytes += info.bytes_total
                total_files += info.files
        self.clean_status_lbl.setText(
            f"Scan complete: {format_bytes(total_bytes)} across {total_files} file(s) ready to clean."
        )

    def update_cleanup_report(self, report: CleanupReport) -> None:
        self.clean_status_lbl.setText(
            f"Cleaned {report.files_deleted} file(s), freed {format_bytes(report.bytes_freed)} "
            f"({report.skipped_locked} locked file(s) skipped)."
        )

    def populate_startup_entries(self, entries: list[StartupEntry]) -> None:
        self._startup_entries = entries
        self.startup_table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            self.startup_table.setItem(row, 0, QTableWidgetItem(entry.name))
            scope_item = QTableWidgetItem(f"{entry.hive} ({'Enabled' if entry.enabled else 'Disabled'})")
            self.startup_table.setItem(row, 1, scope_item)
            self.startup_table.setItem(row, 2, QTableWidgetItem(entry.command))

            btn = QPushButton("Disable" if entry.enabled else "Restore")
            btn.setObjectName("WarningBtn" if entry.enabled else "SafeBtn")
            btn.clicked.connect(
                lambda _checked=False, e=entry, enable=(not entry.enabled): self.startup_toggle_requested.emit(e, enable)
            )
            self.startup_table.setCellWidget(row, 3, btn)
