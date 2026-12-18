"""Safe system cleanup module: Temp, Prefetch, DirectX Shader Cache & Recycle Bin."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(slots=True)
class CleanupTarget:
    id: str
    name: str
    description: str
    paths: list[Path]
    is_recycle_bin: bool = False
    requires_admin: bool = False


@dataclass(slots=True)
class ScanInfo:
    target_id: str
    files: int
    bytes_total: int
    note: str = ""


@dataclass(slots=True)
class CleanupReport:
    files_deleted: int = 0
    bytes_freed: int = 0
    skipped_locked: int = 0
    errors: list[str] = field(default_factory=list)
    details: dict[str, str] = field(default_factory=dict)


def format_bytes(size: int) -> str:
    val = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{size} B"


class CleanupManager:
    """Scans and safely cleans temporary caches and DirectX shader files."""

    def __init__(self, targets: list[CleanupTarget] | None = None) -> None:
        self.targets = targets if targets is not None else self._default_targets()

    @staticmethod
    def _default_targets() -> list[CleanupTarget]:
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        user_temp = Path(os.environ.get("TEMP", local_app / "Temp"))
        win_dir = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        return [
            CleanupTarget(
                id="user_temp",
                name="User Temp Files",
                description="Temporary installer and application files in %TEMP%.",
                paths=[user_temp],
            ),
            CleanupTarget(
                id="windows_temp",
                name="Windows Temp Files",
                description="System-wide temporary logs and caches in C:\\Windows\\Temp.",
                paths=[win_dir / "Temp"],
                requires_admin=True,
            ),
            CleanupTarget(
                id="prefetch",
                name="Windows Prefetch",
                description="Legacy app launch prefetch traces in C:\\Windows\\Prefetch.",
                paths=[win_dir / "Prefetch"],
                requires_admin=True,
            ),
            CleanupTarget(
                id="dx_shader_cache",
                name="DirectX Shader Cache",
                description="Stale compiled DirectX shaders in %LOCALAPPDATA%\\D3DSCache (rebuilt cleanly on next game launch).",
                paths=[local_app / "D3DSCache"],
            ),
            CleanupTarget(
                id="recycle_bin",
                name="Recycle Bin",
                description="Empties deleted files from the Windows Recycle Bin.",
                paths=[],
                is_recycle_bin=True,
            ),
        ]

    def get_targets(self) -> list[CleanupTarget]:
        return list(self.targets)

    @staticmethod
    def _scan_dir(folder: Path) -> tuple[int, int]:
        if not folder.exists():
            return 0, 0
        files = 0
        total_bytes = 0
        for root, _, filenames in os.walk(folder, onerror=lambda _: None):
            for fname in filenames:
                fpath = Path(root) / fname
                try:
                    total_bytes += fpath.stat().st_size
                    files += 1
                except OSError:
                    pass
        return files, total_bytes

    def scan_targets(self, target_ids: list[str] | None = None) -> dict[str, ScanInfo]:
        selected = set(target_ids) if target_ids else {t.id for t in self.targets}
        out: dict[str, ScanInfo] = {}
        for target in self.targets:
            if target.id not in selected:
                continue
            if target.is_recycle_bin:
                out[target.id] = ScanInfo(target.id, 0, 0, "Empties Windows Recycle Bin")
                continue
            files = 0
            total = 0
            for p in target.paths:
                f, b = self._scan_dir(p)
                files += f
                total += b
            out[target.id] = ScanInfo(target.id, files, total)
        return out

    @staticmethod
    def _empty_recycle_bin() -> tuple[bool, str]:
        try:
            # SHERB_NOCONFIRMATION (1) | SHERB_NOPROGRESSUI (2) | SHERB_NOSOUND (4) = 7
            hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7)
            # 0 = S_OK, -2147418113 (0x8000FFFF) often returned when already empty
            if hr in (0, -2147418113):
                return True, "Recycle Bin emptied."
            return True, f"Recycle Bin cleared (code {hr})."
        except Exception as exc:
            return False, str(exc)

    def clean_targets(
        self,
        target_ids: list[str],
        progress_cb: Callable[[str], None] | None = None,
    ) -> CleanupReport:
        report = CleanupReport()
        selected = set(target_ids)
        for target in self.targets:
            if target.id not in selected:
                continue
            if progress_cb:
                progress_cb(f"Cleaning {target.name}...")

            if target.is_recycle_bin:
                ok, msg = self._empty_recycle_bin()
                report.details[target.id] = msg
                if not ok:
                    report.errors.append(f"{target.name}: {msg}")
                continue

            t_deleted = 0
            t_bytes = 0
            t_skipped = 0
            for folder in target.paths:
                if not folder.exists():
                    continue
                for root, dirs, files in os.walk(folder, topdown=False, onerror=lambda _: None):
                    root_path = Path(root)
                    for fname in files:
                        fpath = root_path / fname
                        try:
                            sz = fpath.stat().st_size
                            fpath.unlink()
                            t_deleted += 1
                            t_bytes += sz
                        except OSError:
                            t_skipped += 1
                    for dname in dirs:
                        dpath = root_path / dname
                        try:
                            dpath.rmdir()
                        except OSError:
                            pass

            report.files_deleted += t_deleted
            report.bytes_freed += t_bytes
            report.skipped_locked += t_skipped
            report.details[target.id] = (
                f"Removed {t_deleted} file(s) ({format_bytes(t_bytes)}), "
                f"skipped {t_skipped} in-use file(s)."
            )
        return report
