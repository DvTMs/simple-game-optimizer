"""Main application window connecting sidebar navigation, top action bar, and worker threads."""

from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from core.backup_manager import BackupManager
from core.bios_module import BiosInspector
from core.cleanup_manager import CleanupManager, format_bytes
from core.game_booster import GameBooster, GameProfileManager
from core.gpu_module import GpuInfo, GpuTweaksModule, RebarStatus, pick_primary_gpu
from core.network_tweaks import NetworkManager
from core.system_backend import SystemBackend
from core.system_tweaks import StartupEntry, SystemTweaks
from core.theme_manager import ThemeConfig, ThemeManager
from core.tweak_registry import OperationResult, TweakManager
from ui.dialogs import (
    CustomGameDialog,
    LogViewerDialog,
    NvCleanstallDialog,
    RestorePointDialog,
)
from ui.pages.appearance_page import AppearancePage
from ui.pages.bios_page import BiosPage
from ui.pages.dashboard_page import DashboardPage
from ui.pages.games_page import GamesPage
from ui.pages.gpu_page import GpuPage
from ui.pages.network_page import NetworkPage
from ui.pages.system_page import SystemPage
from ui.theme import build_qss, make_badge, set_active_theme
from ui.workers import WorkerThread


class MainWindow(QMainWindow):
    """Dark-mode Windows Game Optimizer dashboard shell."""

    def __init__(self, base_dir: Path, auto_refresh: bool = True) -> None:
        super().__init__()
        self.base_dir = base_dir
        self.data_dir = base_dir / "data"
        self.backup_dir = base_dir / "backups"

        # Core services
        self.backend = SystemBackend()
        self.backup = BackupManager(self.backup_dir / "original_state.json")
        self.tweak_manager = TweakManager(self.backend, self.backup)
        self.system_tweaks = SystemTweaks(self.backend, self.backup, self.tweak_manager)
        self.cleanup_manager = CleanupManager()
        self.network_manager = NetworkManager(self.backend, self.backup, self.tweak_manager)
        self.gpu_module = GpuTweaksModule(self.backend, self.backup, self.tweak_manager)
        self.booster = GameBooster(self.data_dir, self.backup_dir)
        self.profiles_mgr = GameProfileManager(
            self.backend, self.backup, self.tweak_manager, self.data_dir, self.backup_dir
        )
        self.bios_inspector = BiosInspector(self.backend, self.data_dir)
        self.theme_manager = ThemeManager(self.data_dir)
        set_active_theme(self.theme_manager.get_active_theme())

        self._workers: list[WorkerThread] = []
        self._restore_prompted = False
        self._primary_gpu: GpuInfo | None = None
        self._all_gpus: list[GpuInfo] = []
        self._rebar = RebarStatus("Unknown", "Checking...")
        self._live_watch_active = False

        self.setWindowTitle("Windows Game Optimizer — FPS & Low-Latency Control Center")
        self.resize(1240, 820)
        self.setMinimumSize(1024, 680)

        self._build_ui()
        self._wire_signals()
        self.apply_theme(self.theme_manager.get_active_theme())

        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(4000)
        self._watch_timer.timeout.connect(self._poll_live_game)

        if auto_refresh:
            QTimer.singleShot(50, self.refresh_everything)

    def _build_ui(self) -> None:
        root_widget = QWidget()
        root_widget.setObjectName("RootCanvas")
        self.setCentralWidget(root_widget)
        outer = QVBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Optional Non-Admin Banner
        if not self.backend.is_admin():
            banner = QFrame()
            banner.setObjectName("AdminBanner")
            b_lay = QHBoxLayout(banner)
            b_lay.setContentsMargins(16, 8, 16, 8)
            msg = QLabel(
                "Running without Administrator privileges — Power Plan, HKLM Registry, NIC, and System Restore Point actions require elevation."
            )
            msg.setObjectName("WarnBannerText")
            b_lay.addWidget(msg, 1)
            elev_btn = QPushButton("Restart as Administrator")
            elev_btn.setObjectName("WarningBtn")
            elev_btn.clicked.connect(self._relaunch_admin)
            b_lay.addWidget(elev_btn)
            outer.addWidget(banner)

        # Top Action Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_lay = QHBoxLayout(top_bar)
        top_lay.setContentsMargins(18, 10, 18, 10)
        top_lay.setSpacing(10)

        brand = QLabel("GAME OPTIMIZER")
        brand.setObjectName("BrandTitle")
        top_lay.addWidget(brand)
        top_lay.addWidget(make_badge("OS-LEVEL ONLY", "safe"))
        top_lay.addStretch(1)

        self.btn_refresh = QPushButton("Refresh Live State")
        self.btn_refresh.clicked.connect(self.refresh_everything)
        top_lay.addWidget(self.btn_refresh)

        self.btn_restore_pt = QPushButton("Create Restore Point")
        self.btn_restore_pt.clicked.connect(self.create_restore_point)
        top_lay.addWidget(self.btn_restore_pt)

        self.btn_apply_safe = QPushButton("Apply Safe Tweaks")
        self.btn_apply_safe.setObjectName("SafeBtn")
        self.btn_apply_safe.clicked.connect(self.apply_all_safe_tweaks)
        top_lay.addWidget(self.btn_apply_safe)

        self.btn_undo_all = QPushButton("Undo All")
        self.btn_undo_all.setObjectName("DangerBtn")
        self.btn_undo_all.clicked.connect(self.undo_all_tweaks)
        top_lay.addWidget(self.btn_undo_all)
        outer.addWidget(top_bar)

        # Main Body: Left Sidebar + Stacked Pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(12, 16, 12, 16)
        sb_lay.setSpacing(6)

        self._nav_buttons: list[QPushButton] = []
        nav_labels = [
            "Dashboard",
            "System && Cleanup",
            "Network && Latency",
            "GPU Optimization",
            "Booster && Profiles",
            "BIOS && Firmware",
            "Appearance && Theme",
        ]
        for idx, label in enumerate(nav_labels):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setProperty("active", idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, i=idx: self.switch_page(i))
            self._nav_buttons.append(btn)
            sb_lay.addWidget(btn)

        sb_lay.addStretch(1)
        logs_btn = QPushButton("Activity Log && Backup")
        logs_btn.clicked.connect(self._open_logs_dialog)
        sb_lay.addWidget(logs_btn)

        body.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.dashboard_page = DashboardPage(self.backend, self.backup, self.tweak_manager)
        self.system_page = SystemPage(
            self.tweak_manager, self.system_tweaks.startup_manager, self.cleanup_manager
        )
        self.network_page = NetworkPage(self.tweak_manager, self.network_manager)
        self.gpu_page = GpuPage(self.tweak_manager)
        self.games_page = GamesPage(self.booster, self.profiles_mgr)
        self.bios_page = BiosPage(self.bios_inspector)
        self.appearance_page = AppearancePage(self.theme_manager)

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.system_page)
        self.stack.addWidget(self.network_page)
        self.stack.addWidget(self.gpu_page)
        self.stack.addWidget(self.games_page)
        self.stack.addWidget(self.bios_page)
        self.stack.addWidget(self.appearance_page)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)

        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Ready — reading live Windows state...")

    def _wire_signals(self) -> None:
        # Dashboard
        self.dashboard_page.create_restore_requested.connect(self.create_restore_point)
        self.dashboard_page.apply_safe_requested.connect(self.apply_all_safe_tweaks)
        self.dashboard_page.undo_all_requested.connect(self.undo_all_tweaks)
        self.dashboard_page.navigate_requested.connect(self.switch_page)
        self.dashboard_page.inspect_logs_requested.connect(self._open_logs_dialog)

        # Tweak cards across System / Network / GPU
        self.system_page.tweak_requested.connect(self._on_tweak_toggle)
        self.network_page.tweak_requested.connect(self._on_tweak_toggle)
        self.gpu_page.tweak_requested.connect(self._on_tweak_toggle)

        # Cleanup & Startup
        self.system_page.cleanup_scan_requested.connect(self._run_cleanup_scan)
        self.system_page.cleanup_run_requested.connect(self._run_cleanup)
        self.system_page.startup_toggle_requested.connect(self._on_startup_toggle)
        self.system_page.startup_refresh_requested.connect(self._refresh_startup_list)

        # Network actions
        self.network_page.flush_dns_requested.connect(self._flush_dns)
        self.network_page.apply_dns_requested.connect(self._apply_dns_preset)
        self.network_page.restore_dns_requested.connect(self._restore_dns)
        self.network_page.refresh_adapters_requested.connect(self._refresh_adapters)

        # GPU actions
        self.gpu_page.clear_nv_cache_requested.connect(self._clear_nv_cache)
        self.gpu_page.clear_amd_cache_requested.connect(self._clear_amd_cache)
        self.gpu_page.open_nvcleanstall_requested.connect(
            lambda: NvCleanstallDialog(self).exec()
        )
        self.gpu_page.refresh_gpu_requested.connect(self._refresh_gpu_info)

        # Games & Booster
        self.games_page.boost_now_requested.connect(self._boost_now)
        self.games_page.restore_boost_requested.connect(self._restore_booster)
        self.games_page.live_watch_toggled.connect(self._toggle_live_watch)
        self.games_page.fortnite_res_requested.connect(self._apply_fortnite_res)
        self.games_page.fortnite_restore_requested.connect(self._restore_fortnite_ini)
        self.games_page.add_custom_game_requested.connect(self._add_custom_game)
        self.games_page.remove_custom_game_requested.connect(self._remove_custom_game)
        self.games_page.status_message.connect(lambda m: self.statusBar().showMessage(m, 5000))

        # BIOS & Firmware
        self.bios_page.refresh_requested.connect(self._refresh_bios_info)
        self.bios_page.reboot_uefi_requested.connect(self._reboot_to_uefi)
        self.bios_page.checklist_changed.connect(self._on_bios_checklist_changed)

        # Appearance & Theme
        self.appearance_page.theme_changed.connect(self.apply_theme)

    def apply_theme(self, cfg: ThemeConfig) -> None:
        active = set_active_theme(cfg)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(active))
        for page in (
            self.dashboard_page,
            self.system_page,
            self.network_page,
            self.gpu_page,
            self.games_page,
            self.bios_page,
            self.appearance_page,
        ):
            if hasattr(page, "apply_theme"):
                page.apply_theme(active)
        self.repaint()

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", i == index)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _run_worker(self, fn, on_ok, *args, pass_progress: bool = False, **kwargs) -> None:
        worker = WorkerThread(fn, *args, pass_progress=pass_progress, **kwargs)
        self._workers.append(worker)

        def _cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)
            worker.deleteLater()

        worker.finished_ok.connect(on_ok)
        worker.failed.connect(self._on_worker_error)
        if pass_progress:
            worker.progress.connect(
                lambda c, t, m: self.statusBar().showMessage(f"[{c}/{t}] {m}")
            )
        worker.finished.connect(_cleanup)
        worker.start()

    def _on_worker_error(self, err: str) -> None:
        self.statusBar().showMessage(f"Operation error: {err}", 7000)
        QMessageBox.warning(self, "Operation Error", err)

    def _relaunch_admin(self) -> None:
        main_py = str(self.base_dir / "main.py")
        if self.backend.relaunch_as_admin(main_py):
            QApplication.quit()
        else:
            QMessageBox.warning(
                self, "Elevation Cancelled", "Could not launch elevated Administrator instance."
            )

    # ------------------------------------------------------------------
    # Refreshing Live System State
    # ------------------------------------------------------------------
    def refresh_everything(self) -> None:
        self.statusBar().showMessage("Refreshing live Windows, Network, GPU & Startup state...")

        def _gather():
            gpus = self.gpu_module.detector.detect_gpus()
            primary = pick_primary_gpu(gpus)
            rebar = self.gpu_module.detector.check_rebar_status(primary)
            states = self.tweak_manager.refresh_all()
            adapters = self.network_manager.get_active_adapters()
            startup = self.system_tweaks.startup_manager.list_entries()
            custom_games = self.profiles_mgr.list_custom_games()
            bios_info = self.bios_inspector.detect_bios_info()
            return gpus, primary, rebar, states, adapters, startup, custom_games, bios_info

        def _apply(payload) -> None:
            gpus, primary, rebar, states, adapters, startup, custom_games, bios_info = payload
            self._all_gpus = gpus
            self._primary_gpu = primary
            self._rebar = rebar

            self.dashboard_page.refresh_summary(states, primary, rebar)
            self.system_page.update_tweak_states(states)
            self.system_page.populate_startup_entries(startup)
            self.network_page.update_adapters(adapters)
            self.network_page.update_tweak_states(states)
            self.gpu_page.update_gpu_info(gpus, primary, rebar)
            self.gpu_page.update_tweak_states(states)
            self.games_page.refresh_custom_games(custom_games)
            self.games_page.update_booster_status(self.booster.is_active)
            self.bios_page.update_bios_info(bios_info, rebar)
            self.statusBar().showMessage("Live Windows state synced.", 4000)

        self._run_worker(_gather, _apply)

    def _refresh_tweak_states_only(self) -> None:
        def _done(states) -> None:
            self.dashboard_page.refresh_summary(states, self._primary_gpu, self._rebar)
            self.system_page.update_tweak_states(states)
            self.network_page.update_tweak_states(states)
            self.gpu_page.update_tweak_states(states)

        self._run_worker(self.tweak_manager.refresh_all, _done)

    # ------------------------------------------------------------------
    # Restore Point & Safety Gate
    # ------------------------------------------------------------------
    def _ensure_restore_point_prompt(self) -> bool:
        """Prompts user once per session before applying first tweak. Returns True to proceed."""
        if self._restore_prompted or self.backup.get_last_restore_point() is not None:
            self._restore_prompted = True
            return True

        dlg = RestorePointDialog(self.backend.is_admin(), self)
        if dlg.exec() == 0 or dlg.choice == RestorePointDialog.CHOICE_CANCEL:
            return False

        self._restore_prompted = True
        if dlg.choice == RestorePointDialog.CHOICE_CREATE:
            self.statusBar().showMessage("Creating Windows System Restore Point (may take ~15s)...")
            QApplication.processEvents()
            res = self.backend.create_system_restore_point()
            if res.ok:
                self.backup.record_restore_point("Windows Game Optimizer - Pre-Tweak Backup")
                QMessageBox.information(self, "Restore Point Created", res.stdout)
            else:
                ans = QMessageBox.warning(
                    self,
                    "Restore Point Notice",
                    f"{res.combined_output}\n\nContinue applying tweaks anyway (JSON backup is still active)?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                return ans == QMessageBox.StandardButton.Yes
        return True

    def create_restore_point(self) -> None:
        self.statusBar().showMessage("Creating Windows System Restore Point...")

        def _done(res) -> None:
            if res.ok:
                self.backup.record_restore_point("Windows Game Optimizer - Manual Backup")
                self._refresh_tweak_states_only()
                QMessageBox.information(self, "System Restore Point", res.stdout)
            else:
                QMessageBox.warning(self, "System Restore Point", res.combined_output)
            self.statusBar().showMessage("Ready", 3000)

        self._run_worker(self.backend.create_system_restore_point, _done)

    # ------------------------------------------------------------------
    # Applying & Reverting Tweaks
    # ------------------------------------------------------------------
    def _find_card(self, tweak_id: str):
        for page in (self.system_page, self.network_page, self.gpu_page):
            if tweak_id in page.cards:
                return page.cards[tweak_id]
        return None

    def _on_tweak_toggle(self, tweak_id: str, target_enabled: bool, option: object) -> None:
        card = self._find_card(tweak_id)
        item = self.tweak_manager.get(tweak_id)
        if target_enabled and item and item.warning:
            ans = QMessageBox.warning(
                self,
                "Warning — Proceed with Caution",
                f"Warning: {item.warning}\n\nAre you sure you want to enable '{item.name}'?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                self._refresh_tweak_states_only()
                return

        if target_enabled and not self._ensure_restore_point_prompt():
            self._refresh_tweak_states_only()
            return

        if card:
            card.set_busy(True)

        opt_str = str(option) if option is not None else None
        action_fn = (
            (lambda: self.tweak_manager.apply_tweak(tweak_id, option=opt_str))
            if target_enabled
            else (lambda: self.tweak_manager.revert_tweak(tweak_id))
        )

        def _done(res: OperationResult) -> None:
            if card:
                card.set_busy(False)
            self.statusBar().showMessage(res.message, 6000)
            if not res.ok:
                QMessageBox.warning(self, "Tweak Notice", res.message)
            elif res.requires_reboot:
                QMessageBox.information(self, "Reboot Required", res.message)
            self._refresh_tweak_states_only()

        self._run_worker(action_fn, _done)

    def apply_all_safe_tweaks(self) -> None:
        if not self._ensure_restore_point_prompt():
            return

        vendor = self._primary_gpu.vendor if self._primary_gpu else None
        self.btn_apply_safe.setEnabled(False)
        self.statusBar().showMessage("Applying all Safe tweaks...")

        def _done(results: list[tuple[str, OperationResult]]) -> None:
            self.btn_apply_safe.setEnabled(True)
            ok_cnt = sum(1 for _, r in results if r.ok)
            fail_msgs = [f"• {tid}: {r.message}" for tid, r in results if not r.ok]
            reboot_needed = any(r.ok and r.requires_reboot for _, r in results)
            self._refresh_tweak_states_only()
            summary = f"Applied {ok_cnt} / {len(results)} Safe tweaks."
            if reboot_needed:
                summary += "\n\nSome changes require a Windows reboot to take full effect."
            if fail_msgs:
                summary += "\n\nSkipped / Needs Admin:\n" + "\n".join(fail_msgs[:8])
            QMessageBox.information(self, "Apply Safe Tweaks Complete", summary)
            self.statusBar().showMessage(f"Safe tweaks complete ({ok_cnt}/{len(results)}).", 6000)

        self._run_worker(
            self.tweak_manager.apply_all_safe,
            _done,
            include_gpu_vendor=vendor,
            pass_progress=True,
        )

    def undo_all_tweaks(self) -> None:
        ans = QMessageBox.question(
            self,
            "Confirm Undo All",
            "Restore all modified Windows registry keys, power plans, NIC settings, startup entries, "
            "DNS settings, and custom game priorities back to your original JSON baseline?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        self.btn_undo_all.setEnabled(False)
        self.statusBar().showMessage("Reverting all changes from JSON backup...")

        def _done(results: list[tuple[str, OperationResult]]) -> None:
            self.btn_undo_all.setEnabled(True)
            ok_cnt = sum(1 for _, r in results if r.ok)
            self.refresh_everything()
            QMessageBox.information(
                self,
                "Undo All Complete",
                f"Processed {len(results)} backup item(s); {ok_cnt} succeeded.",
            )

        self._run_worker(self.tweak_manager.undo_all, _done, pass_progress=True)

    # ------------------------------------------------------------------
    # Cleanup, Startup, Network, GPU & Game Handlers
    # ------------------------------------------------------------------
    def _run_cleanup_scan(self, target_ids: list[str]) -> None:
        self.statusBar().showMessage("Scanning temporary & shader cache folders...")
        self._run_worker(
            lambda: self.cleanup_manager.scan_targets(target_ids),
            self.system_page.update_scan_results,
        )

    def _run_cleanup(self, target_ids: list[str]) -> None:
        if not target_ids:
            QMessageBox.information(self, "Cleanup", "Select at least one cleanup target.")
            return
        self.statusBar().showMessage("Cleaning selected temporary caches...")

        def _done(report) -> None:
            self.system_page.update_cleanup_report(report)
            self.statusBar().showMessage(
                f"Cleaned {report.files_deleted} files ({format_bytes(report.bytes_freed)} freed).",
                6000,
            )

        self._run_worker(lambda: self.cleanup_manager.clean_targets(target_ids), _done)

    def _on_startup_toggle(self, entry: StartupEntry, enable: bool) -> None:
        fn = (
            (lambda: self.system_tweaks.startup_manager.enable_entry(entry))
            if enable
            else (lambda: self.system_tweaks.startup_manager.disable_entry(entry))
        )

        def _done(res: OperationResult) -> None:
            self.statusBar().showMessage(res.message, 5000)
            if not res.ok:
                QMessageBox.warning(self, "Startup Manager", res.message)
            self._refresh_startup_list()

        self._run_worker(fn, _done)

    def _refresh_startup_list(self) -> None:
        self._run_worker(
            self.system_tweaks.startup_manager.list_entries,
            self.system_page.populate_startup_entries,
        )

    def _refresh_adapters(self) -> None:
        self._run_worker(self.network_manager.get_active_adapters, self.network_page.update_adapters)

    def _flush_dns(self) -> None:
        def _done(res: OperationResult) -> None:
            self.statusBar().showMessage(res.message, 5000)
            QMessageBox.information(self, "Flush DNS", res.message)

        self._run_worker(self.network_manager.flush_dns, _done)

    def _apply_dns_preset(self, adapter_name: str, preset_key: str) -> None:
        if not adapter_name:
            QMessageBox.warning(self, "DNS", "No active network adapter selected.")
            return

        def _done(res: OperationResult) -> None:
            self.statusBar().showMessage(res.message, 5000)
            if res.ok:
                self._refresh_adapters()
            else:
                QMessageBox.warning(self, "DNS Update", res.message)

        self._run_worker(
            lambda: self.network_manager.apply_dns_preset(adapter_name, preset_key), _done
        )

    def _restore_dns(self, adapter_name: str) -> None:
        def _done(res: OperationResult) -> None:
            self.statusBar().showMessage(res.message, 5000)
            if res.ok:
                self._refresh_adapters()
            else:
                QMessageBox.warning(self, "Restore DNS", res.message)

        self._run_worker(
            lambda: self.network_manager.restore_dns_adapter(adapter_name or None), _done
        )

    def _refresh_gpu_info(self) -> None:
        def _gather():
            gpus = self.gpu_module.detector.detect_gpus()
            primary = pick_primary_gpu(gpus)
            rebar = self.gpu_module.detector.check_rebar_status(primary)
            return gpus, primary, rebar

        def _done(res) -> None:
            gpus, primary, rebar = res
            self._all_gpus = gpus
            self._primary_gpu = primary
            self._rebar = rebar
            self.gpu_page.update_gpu_info(gpus, primary, rebar)

        self._run_worker(_gather, _done)

    def _clear_nv_cache(self) -> None:
        def _done(report) -> None:
            QMessageBox.information(
                self,
                "NVIDIA Shader Cache Cleared",
                f"Removed {report.files_deleted} cache file(s), freed {format_bytes(report.bytes_freed)} "
                f"({report.skipped_locked} active file(s) skipped).",
            )

        self._run_worker(self.gpu_module.clear_nvidia_shader_cache, _done)

    def _clear_amd_cache(self) -> None:
        def _done(report) -> None:
            QMessageBox.information(
                self,
                "AMD Shader Cache Cleared",
                f"Removed {report.files_deleted} cache file(s), freed {format_bytes(report.bytes_freed)} "
                f"({report.skipped_locked} active file(s) skipped).",
            )

        self._run_worker(self.gpu_module.clear_amd_shader_cache, _done)

    def _boost_now(self, targets: list[str], launchers: list[str], mode: str, extra_wl: list[str]) -> None:
        def _done(res) -> None:
            self.games_page.update_booster_status(self.booster.is_active, res.message)
            self.statusBar().showMessage(res.message, 6000)

        self._run_worker(
            lambda: self.booster.boost_now(targets, launchers, mode, extra_wl), _done
        )

    def _restore_booster(self) -> None:
        def _done(res) -> None:
            self.games_page.update_booster_status(self.booster.is_active, res.message)
            self.statusBar().showMessage(res.message, 6000)

        self._run_worker(self.booster.restore_now, _done)

    def _toggle_live_watch(self, enabled: bool) -> None:
        self._live_watch_active = enabled
        if enabled:
            self._watch_timer.start()
            self.statusBar().showMessage("Live Game Booster Watch enabled.", 4000)
        else:
            self._watch_timer.stop()
            self.statusBar().showMessage("Live Game Booster Watch disabled.", 4000)

    def _poll_live_game(self) -> None:
        if not self._live_watch_active:
            return
        running = self.booster.detect_running_game(self.profiles_mgr.list_custom_games())
        if running and not self.booster.is_active:
            targets, launchers, mode, extra_wl = self.games_page.current_booster_config()
            self._boost_now(targets, launchers, mode, extra_wl)
            self.games_page.update_booster_status(True, f"Auto-boosted for {running}")
        elif not running and self.booster.is_active:
            self._restore_booster()

    def _apply_fortnite_res(self, width: int, height: int) -> None:
        res = self.profiles_mgr.apply_fortnite_resolution(width, height)
        if res.ok:
            QMessageBox.information(self, "Fortnite Stretched Resolution", res.message)
        else:
            QMessageBox.warning(self, "Fortnite Config Not Found", res.message)

    def _restore_fortnite_ini(self) -> None:
        res = self.profiles_mgr.restore_fortnite_ini()
        if res.ok:
            QMessageBox.information(self, "Fortnite Config Restored", res.message)
        else:
            QMessageBox.warning(self, "Fortnite Restore", res.message)

    def _add_custom_game(self) -> None:
        dlg = CustomGameDialog(self)
        if dlg.exec() and dlg.result_entry:
            res = self.profiles_mgr.add_or_update_custom_game(dlg.result_entry)
            self.games_page.refresh_custom_games(self.profiles_mgr.list_custom_games())
            self.statusBar().showMessage(res.message, 6000)
            if not res.ok:
                QMessageBox.warning(self, "Custom Game Priority", res.message)

    def _remove_custom_game(self, exe_name: str) -> None:
        res = self.profiles_mgr.remove_custom_game(exe_name)
        self.games_page.refresh_custom_games(self.profiles_mgr.list_custom_games())
        self.statusBar().showMessage(res.message, 5000)

    def _open_logs_dialog(self) -> None:
        LogViewerDialog(self.backend, self.backup, self).exec()

    def _refresh_bios_info(self) -> None:
        def _gather():
            gpus = self.gpu_module.detector.detect_gpus()
            primary = pick_primary_gpu(gpus)
            rebar = self.gpu_module.detector.check_rebar_status(primary)
            bios_info = self.bios_inspector.detect_bios_info()
            return bios_info, rebar

        def _done(res) -> None:
            bios_info, rebar = res
            self._rebar = rebar
            self.bios_page.update_bios_info(bios_info, rebar)
            self.statusBar().showMessage("BIOS & hardware info refreshed.", 4000)

        self._run_worker(_gather, _done)

    def _reboot_to_uefi(self) -> None:
        ans = QMessageBox.warning(
            self,
            "Reboot to UEFI / BIOS Firmware",
            "Save any open work before continuing.\n\n"
            "Windows will restart immediately into your motherboard's UEFI / BIOS setup menu "
            "(runs `shutdown /r /fw /t 3`). Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        res = self.bios_inspector.reboot_to_uefi()
        if res.ok:
            self.statusBar().showMessage(res.message, 5000)
        else:
            QMessageBox.warning(self, "UEFI Reboot Failed", res.message)

    def _on_bios_checklist_changed(self, setting_id: str, checked: bool) -> None:
        self.bios_inspector.set_checked(setting_id, checked)
        self.statusBar().showMessage("Saved BIOS checklist progress.", 3000)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._watch_timer.stop()
        if self.booster.is_active:
            self.booster.restore_now()
        super().closeEvent(event)
