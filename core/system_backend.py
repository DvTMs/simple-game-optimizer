"""Windows OS primitives: elevation, hidden subprocess runner, Restore Points, and winreg."""

from __future__ import annotations

import base64
import ctypes
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows safety
    winreg = None  # type: ignore[assignment]


CREATE_NO_WINDOW = 0x08000000
KEY_WOW64_64KEY = getattr(winreg, "KEY_WOW64_64KEY", 0x0100) if winreg else 0x0100

HIVE_MAP: dict[str, int] = (
    {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKU": winreg.HKEY_USERS,
    }
    if winreg
    else {}
)


@dataclass(slots=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def combined_output(self) -> str:
        parts = [p.strip() for p in (self.stdout, self.stderr) if p and p.strip()]
        return "\n".join(parts)


@dataclass(slots=True)
class LogEntry:
    timestamp: str
    level: str
    action: str
    detail: str


def serialize_reg_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Convert a registry snapshot dict into a JSON-serializable structure."""
    if not snapshot.get("exists"):
        return {"exists": False, "value": None, "type": None, "encoding": None}
    val = snapshot.get("value")
    if isinstance(val, (bytes, bytearray)):
        return {
            "exists": True,
            "value": base64.b64encode(bytes(val)).decode("ascii"),
            "type": snapshot.get("type"),
            "encoding": "base64",
        }
    return {
        "exists": True,
        "value": val,
        "type": snapshot.get("type"),
        "encoding": None,
    }


def deserialize_reg_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    """Restore a JSON-deserialized registry snapshot back into Python/winreg types."""
    if not data or not data.get("exists"):
        return {"exists": False, "value": None, "type": None}
    val = data.get("value")
    if data.get("encoding") == "base64" and isinstance(val, str):
        val = base64.b64decode(val.encode("ascii"))
    return {
        "exists": True,
        "value": val,
        "type": data.get("type"),
    }


class SystemBackend:
    """Handles Windows privilege checks, subprocess execution, Restore Points, and Registry."""

    def __init__(self) -> None:
        self._logs: list[LogEntry] = []
        self._log_lock = threading.RLock()
        self._log_listeners: list[Callable[[LogEntry], None]] = []

    def add_log_listener(self, cb: Callable[[LogEntry], None]) -> None:
        with self._log_lock:
            self._log_listeners.append(cb)

    def log(self, level: str, action: str, detail: str) -> LogEntry:
        entry = LogEntry(
            timestamp=datetime.now().strftime("%H:%M:%S"),
            level=level.upper(),
            action=action,
            detail=detail,
        )
        with self._log_lock:
            self._logs.append(entry)
            if len(self._logs) > 500:
                self._logs = self._logs[-500:]
            listeners = list(self._log_listeners)
        for cb in listeners:
            try:
                cb(entry)
            except Exception:
                pass
        return entry

    def get_logs(self) -> list[LogEntry]:
        with self._log_lock:
            return list(self._logs)

    @staticmethod
    def is_admin() -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    @staticmethod
    def relaunch_as_admin(script_path: str | None = None) -> bool:
        """Request UAC elevation and launch a new elevated instance."""
        try:
            if getattr(sys, "frozen", False):
                exe = sys.executable
                params = ""
                workdir = os.path.dirname(exe) or os.getcwd()
            else:
                target = script_path or os.path.abspath(sys.argv[0])
                exe = sys.executable
                if exe.lower().endswith("python.exe"):
                    pyw = exe[:-10] + "pythonw.exe"
                    if os.path.exists(pyw):
                        exe = pyw
                params = f'"{target}"'
                workdir = os.path.dirname(target) or os.getcwd()
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, params, workdir, 1
            )
            return int(rc) > 32
        except Exception:
            return False

    def run_command(self, args: list[str] | str, timeout: int = 30) -> CommandResult:
        """Run a system command silently without spawning a console window."""
        try:
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
                shell=isinstance(args, str),
                encoding="utf-8",
                errors="replace",
            )
            return CommandResult(proc.returncode, proc.stdout or "", proc.stderr or "")
        except subprocess.TimeoutExpired:
            return CommandResult(-1, "", f"Command timed out after {timeout}s")
        except OSError as exc:
            return CommandResult(-1, "", str(exc))

    def run_powershell(self, script: str, timeout: int = 30) -> CommandResult:
        """Execute a PowerShell snippet silently using -NoProfile -NonInteractive."""
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ]
        return self.run_command(cmd, timeout=timeout)

    def create_system_restore_point(
        self, description: str = "Windows Game Optimizer - Pre-Tweak Backup"
    ) -> CommandResult:
        """Create a Windows System Restore Point via PowerShell Checkpoint-Computer."""
        if not self.is_admin():
            msg = "Administrator privileges are required to create a System Restore Point."
            self.log("WARN", "Restore Point", msg)
            return CommandResult(1, "", msg)

        safe_desc = description.replace("'", "''")
        ps_script = (
            "$ErrorActionPreference = 'Stop'; "
            "try { Enable-ComputerRestore -Drive \"$env:SystemDrive\\\" -ErrorAction SilentlyContinue } catch {}; "
            f"Checkpoint-Computer -Description '{safe_desc}' -RestorePointType 'MODIFY_SETTINGS'"
        )
        res = self.run_powershell(ps_script, timeout=60)
        if res.ok:
            self.log("INFO", "Restore Point", f"Created: {description}")
            return CommandResult(0, f"System Restore Point created: {description}", "")

        combined = res.combined_output
        lowered = combined.lower()
        if "frequency" in lowered or "24" in lowered or "1058" in lowered:
            msg = (
                "Windows skipped creating a new Restore Point because one was already "
                "created within the last 24 hours (Windows safety cooldown)."
            )
            self.log("WARN", "Restore Point", msg)
            return CommandResult(res.returncode, "", msg)
        if "disabled" in lowered or "system protection" in lowered:
            msg = (
                "System Protection appears disabled on the OS drive. Enable it under "
                "System Properties -> System Protection to create restore points."
            )
            self.log("WARN", "Restore Point", msg)
            return CommandResult(res.returncode, "", msg)

        self.log("ERROR", "Restore Point", combined or "Unknown error creating restore point.")
        return res

    @staticmethod
    def _resolve_hive(hive: int | str) -> int:
        if isinstance(hive, int):
            return hive
        key = hive.upper()
        if key not in HIVE_MAP:
            raise ValueError(f"Unsupported registry hive: {hive}")
        return HIVE_MAP[key]

    @staticmethod
    def _access_flags(write: bool = False) -> int:
        base = winreg.KEY_SET_VALUE | winreg.KEY_CREATE_SUB_KEY if write else winreg.KEY_READ
        return base | KEY_WOW64_64KEY

    def reg_read(self, hive: int | str, subkey: str, name: str) -> dict[str, Any]:
        """Read a registry value and return an existence/type/value dict."""
        if winreg is None:
            return {"exists": False, "value": None, "type": None}
        root = self._resolve_hive(hive)
        try:
            with winreg.OpenKey(root, subkey, 0, self._access_flags(write=False)) as key:
                value, reg_type = winreg.QueryValueEx(key, name)
                return {"exists": True, "value": value, "type": reg_type}
        except FileNotFoundError:
            return {"exists": False, "value": None, "type": None}
        except OSError:
            return {"exists": False, "value": None, "type": None}

    def reg_enum_values(self, hive: int | str, subkey: str) -> list[tuple[str, Any, int]]:
        """Enumerate all (name, value, type) tuples in a registry key."""
        if winreg is None:
            return []
        root = self._resolve_hive(hive)
        items: list[tuple[str, Any, int]] = []
        try:
            with winreg.OpenKey(root, subkey, 0, self._access_flags(write=False)) as key:
                idx = 0
                while True:
                    try:
                        name, val, reg_type = winreg.EnumValue(key, idx)
                        items.append((name, val, reg_type))
                        idx += 1
                    except OSError:
                        break
        except OSError:
            pass
        return items

    def reg_enum_subkeys(self, hive: int | str, subkey: str) -> list[str]:
        """List subkey names under a registry key."""
        if winreg is None:
            return []
        root = self._resolve_hive(hive)
        names: list[str] = []
        try:
            with winreg.OpenKey(root, subkey, 0, self._access_flags(write=False)) as key:
                idx = 0
                while True:
                    try:
                        names.append(winreg.EnumKey(key, idx))
                        idx += 1
                    except OSError:
                        break
        except OSError:
            pass
        return names

    def reg_write(
        self, hive: int | str, subkey: str, name: str, value: Any, reg_type: int
    ) -> None:
        if winreg is None:
            raise RuntimeError("winreg is unavailable on this platform")
        root = self._resolve_hive(hive)
        with winreg.CreateKeyEx(root, subkey, 0, self._access_flags(write=True)) as key:
            winreg.SetValueEx(key, name, 0, reg_type, value)

    def reg_delete_value(self, hive: int | str, subkey: str, name: str) -> bool:
        """Delete a registry value if it exists. Returns True if deleted or absent."""
        if winreg is None:
            return False
        root = self._resolve_hive(hive)
        try:
            with winreg.OpenKey(root, subkey, 0, self._access_flags(write=True)) as key:
                winreg.DeleteValue(key, name)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False

    def reg_restore(
        self, hive: int | str, subkey: str, name: str, snapshot: dict[str, Any]
    ) -> None:
        """Restore a registry value from a snapshot (or delete it if it didn't exist)."""
        parsed = (
            deserialize_reg_snapshot(snapshot)
            if "encoding" in snapshot
            else snapshot
        )
        if not parsed.get("exists"):
            self.reg_delete_value(hive, subkey, name)
            return
        reg_type = parsed.get("type")
        if reg_type is None:
            reg_type = winreg.REG_SZ if winreg else 1
        self.reg_write(hive, subkey, name, parsed.get("value"), int(reg_type))
