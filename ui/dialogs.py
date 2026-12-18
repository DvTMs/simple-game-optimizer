"""Dialogs: System Restore Point prompt, NVCleanstall guide, Custom Game, Logs & Backup Inspector."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.backup_manager import BackupManager
from core.game_booster import CustomGameEntry
from core.system_backend import SystemBackend


class RestorePointDialog(QDialog):
    """Prompts the user to create a Windows System Restore Point before applying tweaks."""

    CHOICE_CANCEL = 0
    CHOICE_CREATE = 1
    CHOICE_SKIP = 2

    def __init__(self, is_admin: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice = self.CHOICE_CANCEL
        self.setWindowTitle("Safety Check — Create System Restore Point")
        self.setModal(True)
        self.setMinimumWidth(500)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 20)
        lay.setSpacing(12)

        title = QLabel("Create a Windows System Restore Point?")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setStyleSheet("color: #00E5FF;")
        lay.addWidget(title)

        body = QLabel(
            "Before modifying Windows power schemes, registry keys, or driver settings, "
            "it is strongly recommended to create a System Restore Point.\n\n"
            "• All tweaks also create an automatic JSON baseline backup in backups/original_state.json "
            "so you can revert anytime with 'Undo All'.\n"
            "• A System Restore Point gives you an extra OS-level safety net."
        )
        body.setWordWrap(True)
        body.setStyleSheet("color: #CBD5E1; line-height: 1.4;")
        lay.addWidget(body)

        if not is_admin:
            warn = QLabel(
                "Note: You are not running as Administrator. Windows requires elevation to create "
                "a System Restore Point. You can skip and apply user-level tweaks, or restart as Admin."
            )
            warn.setWordWrap(True)
            warn.setStyleSheet(
                "color: #FBBF24; background-color: #451A03; border: 1px solid #D97706; "
                "border-radius: 6px; padding: 10px;"
            )
            lay.addWidget(warn)

        btns = QHBoxLayout()
        btns.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)

        btns.addStretch(1)

        skip_btn = QPushButton("Skip & Continue")
        skip_btn.clicked.connect(self._on_skip)
        btns.addWidget(skip_btn)

        create_btn = QPushButton("Create Restore Point & Continue")
        create_btn.setObjectName("SafeBtn")
        create_btn.setEnabled(is_admin)
        create_btn.clicked.connect(self._on_create)
        btns.addWidget(create_btn)

        lay.addLayout(btns)

    def _on_create(self) -> None:
        self.choice = self.CHOICE_CREATE
        self.accept()

    def _on_skip(self) -> None:
        self.choice = self.CHOICE_SKIP
        self.accept()


class NvCleanstallDialog(QDialog):
    """Step-by-step clean NVIDIA driver installation guide (NVCleanstall + DDU)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Clean NVIDIA Driver Guide (NVCleanstall + DDU)")
        self.setMinimumSize(620, 440)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        title = QLabel("How to Perform a Bloat-Free NVIDIA Driver Install")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setStyleSheet("color: #00E5FF;")
        lay.addWidget(title)

        guide = QPlainTextEdit()
        guide.setReadOnly(True)
        guide.setPlainText(
            "Why do this?\n"
            "Standard GeForce / NVIDIA App installs bundle telemetry containers, Ansel overlays, and "
            "leftover shader caches that can degrade 1% lows.\n\n"
            "Step 1 — Download Tools:\n"
            "• DDU (Display Driver Uninstaller) from Wagnardsoft\n"
            "• NVCleanstall from TechPowerUp\n\n"
            "Step 2 — Clean Old Drivers (Optional for stutter fixes):\n"
            "1. Disconnect Ethernet/Wi-Fi temporarily (stops Windows Update installing an old driver).\n"
            "2. Boot into Windows Safe Mode -> Run DDU -> Select GPU -> NVIDIA -> 'Clean and restart'.\n\n"
            "Step 3 — Build Minimal Driver with NVCleanstall:\n"
            "1. Launch NVCleanstall -> Select latest recommended WHQL driver.\n"
            "2. Select ONLY: 'Display Driver' + 'PhysX' (skip Telemetry, Ansel, HD Audio if unused).\n"
            "3. In Installation Tweaks, check:\n"
            "   - Disable Installer Telemetry & Advertising\n"
            "   - Unattended Express Installation / Perform a Clean Installation\n"
            "   - Enable Message Signaled Interrupts (MSI Mode) if supported\n"
            "4. Install, reconnect internet, then re-apply NVIDIA tweaks inside this optimizer!"
        )
        lay.addWidget(guide, 1)

        links = QHBoxLayout()
        nv_btn = QPushButton("Open NVCleanstall Page")
        nv_btn.setObjectName("PrimaryBtn")
        nv_btn.clicked.connect(
            lambda: self._open_url("https://www.techpowerup.com/nvcleanstall/")
        )
        ddu_btn = QPushButton("Open DDU Page")
        ddu_btn.clicked.connect(
            lambda: self._open_url("https://www.wagnardsoft.com/display-driver-uninstaller-DDU-")
        )
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        links.addWidget(nv_btn)
        links.addWidget(ddu_btn)
        links.addStretch(1)
        links.addWidget(close_btn)
        lay.addLayout(links)

    @staticmethod
    def _open_url(url: str) -> None:
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(url))


class CustomGameDialog(QDialog):
    """Dialog to pick any game .exe and assign CPU High Priority & High Performance GPU."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Custom Game Executable")
        self.setMinimumWidth(520)
        self.result_entry: CustomGameEntry | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        lay.addWidget(QLabel("Game Display Name:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. Valorant, Counter-Strike 2, Warzone")
        lay.addWidget(self.name_edit)

        lay.addWidget(QLabel("Game Executable (.exe):"))
        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(r"C:\Games\MyGame\Game.exe")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse)
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse_btn)
        lay.addLayout(path_row)

        self.cpu_chk = QCheckBox("Set OS CPU Priority = High (IFEO PerfOptions, requires Admin)")
        self.cpu_chk.setChecked(True)
        lay.addWidget(self.cpu_chk)

        self.gpu_chk = QCheckBox("Set Windows Graphics Preference = High Performance GPU")
        self.gpu_chk.setChecked(True)
        lay.addWidget(self.gpu_chk)

        note = QLabel(
            "Note: Operates strictly via Windows Registry (Image File Execution Options & DirectX UserGpuPreferences). "
            "No game files are touched."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #94A3B8; font-size: 11.5px;")
        lay.addWidget(note)

        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save & Apply")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        btns.addWidget(cancel_btn)
        btns.addWidget(save_btn)
        lay.addLayout(btns)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Game Executable", "", "Executables (*.exe)"
        )
        if path:
            self.path_edit.setText(path)
            if not self.name_edit.text().strip():
                self.name_edit.setText(Path(path).stem)

    def _save(self) -> None:
        raw_path = self.path_edit.text().strip().strip('"')
        if not raw_path:
            return
        exe_name = Path(raw_path).name
        if not exe_name.lower().endswith(".exe"):
            exe_name += ".exe"
        name = self.name_edit.text().strip() or Path(exe_name).stem
        self.result_entry = CustomGameEntry(
            name=name,
            exe_name=exe_name,
            exe_path=raw_path,
            high_cpu_priority=self.cpu_chk.isChecked(),
            high_gpu_preference=self.gpu_chk.isChecked(),
        )
        self.accept()


class LogViewerDialog(QDialog):
    """Displays live optimizer logs and the current JSON backup file."""

    def __init__(
        self, backend: SystemBackend, backup: BackupManager, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Activity Log & JSON Backup Inspector")
        self.setMinimumSize(700, 480)

        lay = QVBoxLayout(self)
        tabs = QTabWidget()

        log_edit = QPlainTextEdit()
        log_edit.setReadOnly(True)
        lines = [
            f"[{e.timestamp}] [{e.level}] {e.action}: {e.detail}"
            for e in backend.get_logs()
        ]
        log_edit.setPlainText("\n".join(lines) if lines else "No activity recorded yet in this session.")
        tabs.addTab(log_edit, "Session Activity Log")

        json_edit = QPlainTextEdit()
        json_edit.setReadOnly(True)
        json_edit.setPlainText(backup.export_snapshot())
        tabs.addTab(json_edit, "Backup Snapshot (original_state.json)")

        lay.addWidget(tabs)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        lay.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)
