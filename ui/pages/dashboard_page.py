"""Dashboard overview page: system status, GPU/ReBAR cards, safety status & quick actions."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.backup_manager import BackupManager
from core.gpu_module import GpuInfo, RebarStatus
from core.system_backend import SystemBackend
from core.theme_manager import ThemeConfig
from core.tweak_registry import TweakManager, TweakState
from ui.theme import (
    density_metrics,
    get_active_theme,
    make_badge,
    make_section_header,
    status_color,
)


class _StatCard(QFrame):
    def __init__(self, title: str, value: str, detail: str = "") -> None:
        super().__init__()
        self.setObjectName("StatCard")
        self._val_kind = "text"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)

        self.title_lbl = QLabel(title.upper())
        self.title_lbl.setObjectName("StatTitle")
        lay.addWidget(self.title_lbl)

        self.val_lbl = QLabel(value)
        self.val_lbl.setWordWrap(True)
        lay.addWidget(self.val_lbl)

        self.detail_lbl = QLabel(detail)
        self.detail_lbl.setObjectName("MutedText")
        self.detail_lbl.setWordWrap(True)
        lay.addWidget(self.detail_lbl)
        self.apply_theme(get_active_theme())

    def set_data(self, value: str, detail: str, kind: str = "text") -> None:
        self._val_kind = kind
        self.val_lbl.setText(value)
        self.detail_lbl.setText(detail)
        self.apply_theme(get_active_theme())

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        col = status_color(self._val_kind, t)
        self.val_lbl.setStyleSheet(
            f"color: {col}; font-size: {t.font_size + 2}px; font-weight: 700;"
        )


class DashboardPage(QScrollArea):
    """Main overview screen with hardware status and one-click optimizer actions."""

    create_restore_requested = pyqtSignal()
    apply_safe_requested = pyqtSignal()
    undo_all_requested = pyqtSignal()
    navigate_requested = pyqtSignal(int)
    inspect_logs_requested = pyqtSignal()

    def __init__(
        self,
        backend: SystemBackend,
        backup: BackupManager,
        manager: TweakManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.backend = backend
        self.backup = backup
        self.manager = manager
        self.setWidgetResizable(True)

        container = QWidget()
        self.setWidget(container)
        self._root_lay = QVBoxLayout(container)
        self._root_lay.setContentsMargins(24, 20, 24, 24)
        self._root_lay.setSpacing(18)
        lay = self._root_lay

        # Hero banner
        hero = QFrame()
        hero.setObjectName("Card")
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(20, 18, 20, 18)
        hero_lay.setSpacing(16)

        hero_text = QVBoxLayout()
        h_title = QLabel("Windows Game Optimizer — Competitive FPS & Low-Latency Suite")
        h_title.setObjectName("HeroTitle")
        hero_text.addWidget(h_title)

        h_sub = QLabel(
            "All optimizations operate strictly at the Windows OS, driver, and network level — "
            "zero game-file injection (safe for EAC, BattlEye, Riot Vanguard, and Ricochet). "
            "Every change backs up your original Windows state to JSON before modifying."
        )
        h_sub.setWordWrap(True)
        h_sub.setObjectName("SubText")
        hero_text.addWidget(h_sub)
        hero_lay.addLayout(hero_text, 1)

        badge_col = QVBoxLayout()
        badge_col.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        badge_col.addWidget(make_badge("ANTI-CHEAT SAFE", "safe"))
        badge_col.addWidget(make_badge("JSON REVERSIBLE", "info"))
        hero_lay.addLayout(badge_col)
        lay.addWidget(hero)

        # 4 Status Stat Cards
        grid = QGridLayout()
        grid.setSpacing(14)

        self.card_priv = _StatCard("Privileges", "Checking...", "")
        self.card_gpu = _StatCard("Primary GPU & ReBAR / SAM", "Detecting...", "")
        self.card_tweaks = _StatCard("Active Optimizations", "0 / 0", "")
        self.card_backup = _StatCard("Safety & Restore Point", "Ready", "")

        grid.addWidget(self.card_priv, 0, 0)
        grid.addWidget(self.card_gpu, 0, 1)
        grid.addWidget(self.card_tweaks, 1, 0)
        grid.addWidget(self.card_backup, 1, 1)
        lay.addLayout(grid)

        # Quick Actions Card
        lay.addWidget(
            make_section_header(
                "Quick Actions",
                "Recommended workflow: Create a System Restore Point -> Apply Safe Tweaks -> Tune GPU & Game Profile.",
            )
        )
        actions_card = QFrame()
        actions_card.setObjectName("Card")
        ac_lay = QHBoxLayout(actions_card)
        ac_lay.setContentsMargins(16, 16, 16, 16)
        ac_lay.setSpacing(12)

        btn_rp = QPushButton("1. Create Restore Point")
        btn_rp.clicked.connect(self.create_restore_requested.emit)
        ac_lay.addWidget(btn_rp)

        btn_safe = QPushButton("2. Apply All Safe Tweaks")
        btn_safe.setObjectName("SafeBtn")
        btn_safe.clicked.connect(self.apply_safe_requested.emit)
        ac_lay.addWidget(btn_safe)

        btn_gpu = QPushButton("Open GPU Tweaks")
        btn_gpu.setObjectName("PrimaryBtn")
        btn_gpu.clicked.connect(lambda: self.navigate_requested.emit(3))
        ac_lay.addWidget(btn_gpu)

        btn_booster = QPushButton("Open Game Booster")
        btn_booster.clicked.connect(lambda: self.navigate_requested.emit(4))
        ac_lay.addWidget(btn_booster)

        btn_bios = QPushButton("Open BIOS Guide")
        btn_bios.clicked.connect(lambda: self.navigate_requested.emit(5))
        ac_lay.addWidget(btn_bios)

        btn_logs = QPushButton("Logs & JSON Backup")
        btn_logs.clicked.connect(self.inspect_logs_requested.emit)
        ac_lay.addWidget(btn_logs)

        btn_undo = QPushButton("Undo All Changes")
        btn_undo.setObjectName("DangerBtn")
        btn_undo.clicked.connect(self.undo_all_requested.emit)
        ac_lay.addWidget(btn_undo)

        lay.addWidget(actions_card)

        # Safety Legend Card
        legend = QFrame()
        legend.setObjectName("Card")
        leg_lay = QVBoxLayout(legend)
        leg_lay.setContentsMargins(16, 14, 16, 14)
        leg_lay.setSpacing(8)
        leg_title = QLabel("Risk Label Legend")
        leg_title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        leg_lay.addWidget(leg_title)

        r1 = QHBoxLayout()
        r1.addWidget(make_badge("SAFE", "safe"))
        r1.addWidget(
            QLabel("Zero security or stability risk. Applied automatically by 'Apply Safe Tweaks'."), 1
        )
        leg_lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(make_badge("CAUTION", "caution"))
        r2.addWidget(
            QLabel(
                "Trade-off or hardware-dependent (e.g., disabling Memory Integrity/VBS reduces OS kernel isolation, "
                "or HAGS/Radeon Boost vary by title). Must be toggled manually."
            ),
            1,
        )
        leg_lay.addLayout(r2)
        lay.addWidget(legend)
        lay.addStretch(1)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        m = density_metrics(t.density)
        self._root_lay.setContentsMargins(m["page_h"], m["page_v"], m["page_h"], m["page_v"])
        self._root_lay.setSpacing(m["page_gap"] + 2)
        for card in (self.card_priv, self.card_gpu, self.card_tweaks, self.card_backup):
            card.apply_theme(t)

    def refresh_summary(
        self,
        states: dict[str, TweakState],
        primary_gpu: GpuInfo | None,
        rebar: RebarStatus,
    ) -> None:
        is_admin = self.backend.is_admin()
        if is_admin:
            self.card_priv.set_data(
                "Administrator (Elevated)",
                "Full access to Power Plans, HKLM Registry, NIC, and System Restore.",
                "safe",
            )
        else:
            self.card_priv.set_data(
                "Standard User (Limited)",
                "User-level tweaks work; restart as Administrator for power/NIC/VBS tweaks.",
                "caution",
            )

        if primary_gpu:
            vram_txt = f" | {primary_gpu.vram_mb} MB VRAM" if primary_gpu.vram_mb else ""
            self.card_gpu.set_data(
                f"{primary_gpu.name}",
                f"Vendor: {primary_gpu.vendor}{vram_txt} | Driver: {primary_gpu.driver_version}\n"
                f"ReBAR / SAM: {rebar.status} — {rebar.detail}",
                "accent" if rebar.status == "Enabled" else "text",
            )
        else:
            self.card_gpu.set_data("No GPU Detected", rebar.detail, "caution")

        total = len(states)
        active = sum(1 for s in states.values() if s.enabled)
        tracked = len(self.backup.list_modified_ids())
        self.card_tweaks.set_data(
            f"{active} / {total} Tweaks Active",
            f"{tracked} category/tweak backup entry(ies) currently stored for Undo All.",
            "safe" if active else "text",
        )

        rp = self.backup.get_last_restore_point()
        if rp:
            self.card_backup.set_data(
                "Restore Point Recorded",
                f"{rp.get('description')}\nCreated: {rp.get('timestamp')}",
                "safe",
            )
        else:
            self.card_backup.set_data(
                "No Restore Point Recorded Yet",
                "You will be prompted automatically before your first tweak, or click 'Create Restore Point'.",
                "caution",
            )
