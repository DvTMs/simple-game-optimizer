"""Game Booster (Live Mode) & Competitive Game Profiles + Custom .exe Priority Manager."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.game_booster import (
    DEFAULT_BLOAT_TARGETS,
    LAUNCHER_WHITELIST_PRESETS,
    CustomGameEntry,
    GameBooster,
    GameProfileManager,
)
from core.theme_manager import ThemeConfig
from ui.theme import density_metrics, get_active_theme, make_badge, make_section_header, status_color


class GamesPage(QWidget):
    """Houses the Live Game Booster and per-game optimization profiles."""

    boost_now_requested = pyqtSignal(list, list, str, list)  # targets, launchers, mode, extra_wl
    restore_boost_requested = pyqtSignal()
    live_watch_toggled = pyqtSignal(bool)
    fortnite_res_requested = pyqtSignal(int, int)
    fortnite_restore_requested = pyqtSignal()
    add_custom_game_requested = pyqtSignal()
    remove_custom_game_requested = pyqtSignal(str)
    status_message = pyqtSignal(str)

    def __init__(
        self,
        booster: GameBooster,
        profiles_mgr: GameProfileManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.booster = booster
        self.profiles_mgr = profiles_mgr
        self._booster_active = False

        self._launcher_checks: dict[str, QCheckBox] = {}
        self._bloat_checks: dict[str, QCheckBox] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_booster_tab(), "Live Game Booster")
        self.tabs.addTab(self._build_profiles_tab(), "Game Profiles & Custom .exe")
        root.addWidget(self.tabs)

    # ------------------------------------------------------------------
    # Tab 1: Live Game Booster
    # ------------------------------------------------------------------
    def _build_booster_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 20)
        lay.setSpacing(14)

        # Status & Live Watch Banner
        status_card = QFrame()
        status_card.setObjectName("Card")
        s_lay = QHBoxLayout(status_card)
        s_lay.setContentsMargins(16, 14, 16, 14)

        left = QVBoxLayout()
        self.booster_state_lbl = QLabel("Booster State: Idle")
        self.booster_state_lbl.setObjectName("AccentText")
        left.addWidget(self.booster_state_lbl)
        left.addWidget(
            QLabel(
                "Temporarily suspends (freezes CPU usage) or closes non-essential background apps while gaming, "
                "protecting your active game launcher."
            )
        )
        s_lay.addLayout(left, 1)

        right = QVBoxLayout()
        self.live_watch_chk = QCheckBox("Auto-Boost When Game Launches (Live Watch)")
        self.live_watch_chk.toggled.connect(self.live_watch_toggled.emit)
        right.addWidget(self.live_watch_chk)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Boost Mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Suspend Processes (Recommended - Instant Resume)", "suspend")
        self.mode_combo.addItem("Close & Relaunch Later", "close")
        mode_row.addWidget(self.mode_combo)
        right.addLayout(mode_row)
        s_lay.addLayout(right)
        lay.addWidget(status_card)

        # Whitelist Launchers
        lay.addWidget(
            make_section_header(
                "Launcher Whitelist (Protected — Never Suspended/Closed)",
                "Keep the launcher(s) required by your current game checked so anti-cheat and authentication stay alive.",
            )
        )
        wl_card = QFrame()
        wl_card.setObjectName("Card")
        wl_lay = QVBoxLayout(wl_card)
        wl_lay.setContentsMargins(16, 12, 16, 12)
        grid_row = QHBoxLayout()
        for name in LAUNCHER_WHITELIST_PRESETS:
            chk = QCheckBox(name)
            chk.setChecked(name in ("Steam", "Epic Games", "Riot Client"))
            self._launcher_checks[name] = chk
            grid_row.addWidget(chk)
        wl_lay.addLayout(grid_row)

        extra_wl_row = QHBoxLayout()
        extra_wl_row.addWidget(QLabel("Extra Whitelist .exe (comma-separated):"))
        self.extra_wl_edit = QLineEdit()
        self.extra_wl_edit.setPlaceholderText("e.g. obs64.exe, voicemeeter.exe")
        extra_wl_row.addWidget(self.extra_wl_edit, 1)
        wl_lay.addLayout(extra_wl_row)
        lay.addWidget(wl_card)

        # Target Bloatware
        lay.addWidget(
            make_section_header(
                "Background Apps to Suspend / Close During Gaming",
                "Checked categories will be paused when Boost is triggered (unless whitelisted above).",
            )
        )
        bloat_card = QFrame()
        bloat_card.setObjectName("Card")
        bl_lay = QVBoxLayout(bloat_card)
        bl_lay.setContentsMargins(16, 12, 16, 12)
        for group_name in DEFAULT_BLOAT_TARGETS:
            chk = QCheckBox(group_name)
            chk.setChecked("Discord" not in group_name)
            self._bloat_checks[group_name] = chk
            bl_lay.addWidget(chk)

        custom_row = QHBoxLayout()
        custom_row.addWidget(QLabel("Extra Target .exe (comma-separated):"))
        self.extra_target_edit = QLineEdit()
        self.extra_target_edit.setPlaceholderText("e.g. spotify.exe, medal.exe")
        custom_row.addWidget(self.extra_target_edit, 1)
        bl_lay.addLayout(custom_row)
        lay.addWidget(bloat_card)

        # Action Buttons
        act_row = QHBoxLayout()
        act_row.addStretch(1)
        self.restore_btn = QPushButton("Restore Background Apps Now")
        self.restore_btn.setObjectName("SafeBtn")
        self.restore_btn.clicked.connect(self.restore_boost_requested.emit)
        act_row.addWidget(self.restore_btn)

        self.boost_btn = QPushButton("Activate Game Booster Now")
        self.boost_btn.setObjectName("PrimaryBtn")
        self.boost_btn.clicked.connect(self._emit_boost)
        act_row.addWidget(self.boost_btn)
        lay.addLayout(act_row)
        lay.addStretch(1)
        return scroll

    def current_booster_config(self) -> tuple[list[str], list[str], str, list[str]]:
        targets: list[str] = []
        for gname, chk in self._bloat_checks.items():
            if chk.isChecked():
                targets.extend(DEFAULT_BLOAT_TARGETS[gname])
        for raw in self.extra_target_edit.text().split(","):
            if raw.strip():
                targets.append(raw.strip())
        launchers = [name for name, chk in self._launcher_checks.items() if chk.isChecked()]
        extra_wl = [x.strip() for x in self.extra_wl_edit.text().split(",") if x.strip()]
        mode = str(self.mode_combo.currentData() or "suspend")
        return targets, launchers, mode, extra_wl

    def _emit_boost(self) -> None:
        targets, launchers, mode, extra_wl = self.current_booster_config()
        self.boost_now_requested.emit(targets, launchers, mode, extra_wl)

    def apply_theme(self, cfg: ThemeConfig | None = None) -> None:
        t = cfg or get_active_theme()
        col = status_color("safe", t) if self._booster_active else t.accent_secondary
        self.booster_state_lbl.setStyleSheet(
            f"color: {col}; font-size: {t.font_size + 1}px; font-weight: 700;"
        )

    def update_booster_status(self, active: bool, detail: str = "") -> None:
        self._booster_active = bool(active)
        if active:
            self.booster_state_lbl.setText(f"Booster State: ACTIVE — {detail}" if detail else "Booster State: ACTIVE")
        else:
            self.booster_state_lbl.setText(f"Booster State: Idle ({detail})" if detail else "Booster State: Idle")
        self.apply_theme(get_active_theme())

    # ------------------------------------------------------------------
    # Tab 2: Built-in Game Profiles & Custom .exe Priorities
    # ------------------------------------------------------------------
    def _build_profiles_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 20)
        lay.setSpacing(14)

        profiles = self.profiles_mgr.load_profiles()
        for prof in profiles:
            lay.addWidget(self._build_profile_card(prof))

        # Custom .exe Priority Manager
        lay.addWidget(
            make_section_header(
                "Generic / Custom Game Executable Priority Manager",
                "Add any game .exe (Valorant, CS2, Warzone, etc.) to automatically set OS CPU High Priority and High Performance GPU.",
            )
        )
        custom_card = QFrame()
        custom_card.setObjectName("Card")
        c_lay = QVBoxLayout(custom_card)
        c_lay.setContentsMargins(16, 14, 16, 14)
        c_lay.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("Configured Custom Games:"), 1)
        add_btn = QPushButton("+ Add Game .exe")
        add_btn.setObjectName("PrimaryBtn")
        add_btn.clicked.connect(self.add_custom_game_requested.emit)
        top.addWidget(add_btn)
        c_lay.addLayout(top)

        self.custom_table = QTableWidget(0, 5)
        self.custom_table.setHorizontalHeaderLabels(
            ["Game", "Executable", "CPU High", "GPU HighPerf", "Action"]
        )
        self.custom_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.custom_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_table.setMinimumHeight(160)
        self.custom_table.verticalHeader().setVisible(False)
        c_lay.addWidget(self.custom_table)
        lay.addWidget(custom_card)
        lay.addStretch(1)
        return scroll

    def _build_profile_card(self, prof: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel(f"{prof.get('name')}  ({prof.get('engine')})")
        title.setObjectName("HeroTitle")
        header.addWidget(title, 1)
        header.addWidget(make_badge(str(prof.get("launcher") or ""), "info"))
        lay.addLayout(header)

        summary = QLabel(prof.get("summary", ""))
        summary.setWordWrap(True)
        summary.setObjectName("SubText")
        lay.addWidget(summary)

        # Launch options copy row
        launch_opts = prof.get("launch_options", "")
        if launch_opts:
            lo_row = QHBoxLayout()
            lo_row.addWidget(QLabel("Recommended Launch Options:"))
            lo_edit = QLineEdit(launch_opts)
            lo_edit.setReadOnly(True)
            copy_btn = QPushButton("Copy")
            copy_btn.clicked.connect(lambda _c=False, txt=launch_opts: self._copy_text(txt, "Copied launch options"))
            lo_row.addWidget(lo_edit, 1)
            lo_row.addWidget(copy_btn)
            lay.addLayout(lo_row)

        # Settings table
        settings = prof.get("settings") or []
        table = QTableWidget(len(settings), 3)
        table.setHorizontalHeaderLabels(["In-Game Setting", "Recommended Value", "Why It Improves FPS / Latency"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setFixedHeight(min(280, 38 + 30 * len(settings)))

        for r, s in enumerate(settings):
            table.setItem(r, 0, QTableWidgetItem(s.get("setting", "")))
            table.setItem(r, 1, QTableWidgetItem(s.get("recommended", "")))
            table.setItem(r, 2, QTableWidgetItem(s.get("reason", "")))
        lay.addWidget(table)

        # Tips
        for tip in prof.get("tips") or []:
            t_lbl = QLabel(f"• {tip}")
            t_lbl.setWordWrap(True)
            t_lbl.setObjectName("MutedText")
            lay.addWidget(t_lbl)

        # Special Fortnite Stretched Resolution Helper
        if prof.get("id") == "fortnite":
            fn_box = QFrame()
            fn_box.setObjectName("SubBox")
            fn_lay = QHBoxLayout(fn_box)
            fn_lay.setContentsMargins(12, 8, 12, 8)
            self.fn_res_lbl = QLabel("Fortnite Stretched Resolution Helper (GameUserSettings.ini):")
            fn_lay.addWidget(self.fn_res_lbl, 1)

            self.fn_res_combo = QComboBox()
            self.fn_res_combo.addItem("1720 x 1080 (Competitive Stretch)", (1720, 1080))
            self.fn_res_combo.addItem("1680 x 1050 (16:10 Stretch)", (1680, 1050))
            self.fn_res_combo.addItem("1440 x 1080 (4:3 Classic Stretch)", (1440, 1080))
            self.fn_res_combo.addItem("1920 x 1080 (Native 16:9)", (1920, 1080))
            fn_lay.addWidget(self.fn_res_combo)

            apply_fn_btn = QPushButton("Apply to INI")
            apply_fn_btn.setObjectName("PrimaryBtn")
            apply_fn_btn.clicked.connect(
                lambda: self.fortnite_res_requested.emit(*self.fn_res_combo.currentData())
            )
            fn_lay.addWidget(apply_fn_btn)

            rest_fn_btn = QPushButton("Restore Original INI")
            rest_fn_btn.clicked.connect(self.fortnite_restore_requested.emit)
            fn_lay.addWidget(rest_fn_btn)
            lay.addWidget(fn_box)

        # Special Apex Autoexec Copy Box
        if prof.get("autoexec_cfg"):
            ae_row = QHBoxLayout()
            ae_row.addWidget(QLabel("Recommended autoexec.cfg:"), 1)
            copy_ae_btn = QPushButton("Copy autoexec.cfg")
            copy_ae_btn.setObjectName("PrimaryBtn")
            copy_ae_btn.clicked.connect(
                lambda _c=False, txt=prof["autoexec_cfg"]: self._copy_text(txt, "Copied Apex autoexec.cfg")
            )
            ae_row.addWidget(copy_ae_btn)
            lay.addLayout(ae_row)

            ae_box = QPlainTextEdit(prof["autoexec_cfg"])
            ae_box.setReadOnly(True)
            ae_box.setMaximumHeight(130)
            lay.addWidget(ae_box)

        return card

    def _copy_text(self, text: str, msg: str) -> None:
        QApplication.clipboard().setText(text)
        self.status_message.emit(msg)

    def refresh_custom_games(self, entries: list[CustomGameEntry]) -> None:
        self.custom_table.setRowCount(len(entries))
        for r, entry in enumerate(entries):
            self.custom_table.setItem(r, 0, QTableWidgetItem(entry.name))
            self.custom_table.setItem(r, 1, QTableWidgetItem(entry.exe_path or entry.exe_name))
            self.custom_table.setItem(r, 2, QTableWidgetItem("High" if entry.high_cpu_priority else "Default"))
            self.custom_table.setItem(r, 3, QTableWidgetItem("High Performance" if entry.high_gpu_preference else "Default"))

            rm_btn = QPushButton("Remove & Revert")
            rm_btn.setObjectName("DangerBtn")
            rm_btn.clicked.connect(
                lambda _c=False, exe=entry.exe_name: self.remove_custom_game_requested.emit(exe)
            )
            self.custom_table.setCellWidget(r, 4, rm_btn)
