"""Game Booster (live process suspension/closure), Game Profiles, Fortnite INI & Custom .exe Priorities."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil

from core.backup_manager import BackupManager
from core.system_backend import (
    SystemBackend,
    deserialize_reg_snapshot,
    serialize_reg_snapshot,
)
from core.tweak_registry import OperationResult, TweakManager

try:
    import winreg
    REG_DWORD = winreg.REG_DWORD
    REG_SZ = winreg.REG_SZ
except ImportError:  # pragma: no cover
    REG_DWORD = 4
    REG_SZ = 1


LAUNCHER_WHITELIST_PRESETS: dict[str, list[str]] = {
    "Steam": ["steam.exe", "steamwebhelper.exe", "steamservice.exe"],
    "Epic Games": ["epicgameslauncher.exe", "epicwebhelper.exe", "eosoverlayrenderer-win64-shipping.exe"],
    "Riot Client": ["riotclientservices.exe", "riotclientux.exe", "riotclientuxrender.exe", "vgtray.exe"],
    "Battle.net": ["battle.net.exe", "agent.exe"],
    "EA App": ["eadesktop.exe", "eabackgroundservice.exe", "ealocalhostsvc.exe"],
    "Rockstar Games": ["launcher.exe", "launcherpatcher.exe", "socialclubhelper.exe"],
}

DEFAULT_BLOAT_TARGETS: dict[str, list[str]] = {
    "Web Browsers (Chrome / Edge / Firefox / Opera / Brave)": [
        "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "opera_gx.exe", "brave.exe"
    ],
    "RGB & Peripheral Bloatware (iCUE / Armoury Crate / LGHUB / Synapse)": [
        "icue.exe", "corsair.service.exe", "armourycrate.exe", "lghub.exe", "lghub_agent.exe", "razer synapse 3.exe", "rzsynapse.exe"
    ],
    "Background Sync & Communication (OneDrive / Teams / Slack / Wallpaper Engine)": [
        "onedrive.exe", "teams.exe", "ms-teams.exe", "slack.exe", "wallpaper32.exe", "wallpaper64.exe"
    ],
    "Discord (Optional - uncheck if using voice comms)": [
        "discord.exe"
    ],
    "Non-Active Launchers (Auto-whitelisted if selected above)": [
        "steam.exe", "epicgameslauncher.exe", "riotclientservices.exe", "battle.net.exe", "eadesktop.exe", "launcher.exe"
    ],
}

WATCHED_GAME_EXES: dict[str, str] = {
    "fortniteclient-win64-shipping.exe": "Fortnite",
    "r5apex.exe": "Apex Legends",
    "r5apex_dx12.exe": "Apex Legends (DX12)",
    "valorant-win64-shipping.exe": "Valorant",
    "cod.exe": "Call of Duty / Warzone",
    "gta5.exe": "GTA V",
    "gta5_enhanced.exe": "GTA V Enhanced",
}


@dataclass(slots=True)
class CustomGameEntry:
    name: str
    exe_name: str
    exe_path: str
    high_cpu_priority: bool = True
    high_gpu_preference: bool = True


@dataclass(slots=True)
class BoosterResult:
    ok: bool
    mode: str
    affected: list[str] = field(default_factory=list)
    skipped_whitelisted: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    message: str = ""


class GameBooster:
    """Suspends or closes non-essential background processes during gaming and restores them."""

    def __init__(self, data_dir: str | Path, backup_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.backup_dir = Path(backup_dir)
        self.session_file = self.backup_dir / "booster_session.json"
        self._suspended_pids: list[dict[str, Any]] = []
        self._closed_apps: list[dict[str, Any]] = []
        self._active = False
        self._load_session()

    @property
    def is_active(self) -> bool:
        return self._active or bool(self._suspended_pids) or bool(self._closed_apps)

    def _load_session(self) -> None:
        if not self.session_file.exists():
            return
        try:
            raw = json.loads(self.session_file.read_text(encoding="utf-8"))
            self._suspended_pids = list(raw.get("suspended") or [])
            self._closed_apps = list(raw.get("closed") or [])
            self._active = bool(raw.get("active", False))
        except (OSError, json.JSONDecodeError):
            pass

    def _save_session(self) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "active": self._active,
            "suspended": self._suspended_pids,
            "closed": self._closed_apps,
        }
        tmp = self.session_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.session_file)

    @staticmethod
    def build_whitelist(selected_launchers: list[str], extra_exes: list[str] | None = None) -> set[str]:
        wl: set[str] = set()
        for launcher in selected_launchers:
            for exe in LAUNCHER_WHITELIST_PRESETS.get(launcher, []):
                wl.add(exe.lower())
        for exe in extra_exes or []:
            if exe.strip():
                wl.add(exe.strip().lower())
        return wl

    @staticmethod
    def detect_running_game(custom_games: list[CustomGameEntry] | None = None) -> str | None:
        targets = dict(WATCHED_GAME_EXES)
        for cg in custom_games or []:
            targets[cg.exe_name.lower()] = cg.name
        for proc in psutil.process_iter(["name"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if pname in targets:
                    return targets[pname]
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return None

    def boost_now(
        self,
        target_exes: list[str],
        whitelist_launchers: list[str],
        mode: str = "suspend",  # "suspend" | "close"
        extra_whitelist: list[str] | None = None,
    ) -> BoosterResult:
        targets = {t.strip().lower() for t in target_exes if t.strip()}
        whitelist = self.build_whitelist(whitelist_launchers, extra_whitelist)
        affected: list[str] = []
        skipped: list[str] = []
        errors: list[str] = []
        seen_relaunch_exes: set[str] = set()

        for proc in psutil.process_iter(["pid", "name", "exe", "cmdline", "cwd"]):
            try:
                pname = (proc.info.get("name") or "").lower()
                if not pname or pname not in targets:
                    continue
                if pname in whitelist:
                    if pname not in skipped:
                        skipped.append(pname)
                    continue

                if mode == "suspend":
                    if any(x["pid"] == proc.pid for x in self._suspended_pids):
                        continue
                    proc.suspend()
                    self._suspended_pids.append({"pid": proc.pid, "name": proc.info.get("name")})
                    affected.append(f"{proc.info.get('name')} (PID {proc.pid})")
                else:
                    exe_path = proc.info.get("exe") or ""
                    cmdline = proc.info.get("cmdline") or ([exe_path] if exe_path else [])
                    cwd = proc.info.get("cwd") or None
                    proc.terminate()
                    if exe_path and exe_path.lower() not in seen_relaunch_exes:
                        seen_relaunch_exes.add(exe_path.lower())
                        self._closed_apps.append(
                            {"name": proc.info.get("name"), "exe": exe_path, "cmdline": cmdline, "cwd": cwd}
                        )
                    affected.append(f"{proc.info.get('name')} (PID {proc.pid})")
            except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
                errors.append(f"{proc.info.get('name', proc.pid)}: {exc}")
            except Exception as exc:
                errors.append(str(exc))

        self._active = True
        self._save_session()
        action_word = "Suspended" if mode == "suspend" else "Closed"
        msg = (
            f"{action_word} {len(affected)} background process(es). "
            f"Whitelisted {len(skipped)} launcher process(es)."
        )
        return BoosterResult(
            ok=True,
            mode=mode,
            affected=affected,
            skipped_whitelisted=skipped,
            errors=errors,
            message=msg,
        )

    def restore_now(self) -> BoosterResult:
        restored: list[str] = []
        errors: list[str] = []

        for item in list(self._suspended_pids):
            pid = item.get("pid")
            name = item.get("name", pid)
            try:
                p = psutil.Process(pid)
                p.resume()
                restored.append(f"Resumed {name} (PID {pid})")
            except psutil.NoSuchProcess:
                pass
            except Exception as exc:
                errors.append(f"Resume {name}: {exc}")

        for item in list(self._closed_apps):
            cmd = item.get("cmdline") or ([item["exe"]] if item.get("exe") else [])
            if not cmd:
                continue
            try:
                subprocess.Popen(
                    cmd,
                    cwd=item.get("cwd") or None,
                    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
                )
                restored.append(f"Relaunched {item.get('name')}")
            except Exception as exc:
                errors.append(f"Relaunch {item.get('name')}: {exc}")

        self._suspended_pids.clear()
        self._closed_apps.clear()
        self._active = False
        self._save_session()
        return BoosterResult(
            ok=len(errors) == 0,
            mode="restore",
            affected=restored,
            errors=errors,
            message=f"Restored {len(restored)} background app(s)." if restored else "Booster state cleared.",
        )


class GameProfileManager:
    """Loads built-in competitive game profiles, Fortnite INI stretched-res helper, and Custom .exe priorities."""

    IFEO_BASE = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options"
    GPU_PREFS_KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
    CUSTOM_BACKUP_KEY = "custom_game_priorities"

    def __init__(
        self,
        backend: SystemBackend,
        backup: BackupManager,
        manager: TweakManager,
        data_dir: str | Path,
        backup_dir: str | Path,
    ) -> None:
        self.backend = backend
        self.backup = backup
        self.manager = manager
        self.data_dir = Path(data_dir)
        self.backup_dir = Path(backup_dir)
        self.profiles_file = self.data_dir / "game_profiles.json"
        self.custom_games_file = self.data_dir / "custom_games.json"
        self.manager.register_extra_undo("Custom Game Priorities", self.revert_all_custom_priorities)

    def load_profiles(self) -> list[dict[str, Any]]:
        target = self.profiles_file
        if not target.exists():
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                fallback = Path(meipass) / "data" / "game_profiles.json"
                if fallback.exists():
                    target = fallback
        if not target.exists():
            return []
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            return list(raw.get("profiles") or [])
        except (OSError, json.JSONDecodeError):
            return []

    # ------------------------------------------------------------------
    # Fortnite GameUserSettings.ini Safe Stretched Resolution Helper
    # ------------------------------------------------------------------
    @staticmethod
    def default_fortnite_ini_path() -> Path:
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return local_app / "FortniteGame" / "Saved" / "Config" / "WindowsClient" / "GameUserSettings.ini"

    def read_fortnite_resolution(self, ini_path: Path | None = None) -> tuple[int, int] | None:
        target = ini_path or self.default_fortnite_ini_path()
        if not target.exists():
            return None
        try:
            text = target.read_text(encoding="utf-8", errors="replace")
            w_m = re.search(r"^ResolutionSizeX=(\d+)", text, re.MULTILINE)
            h_m = re.search(r"^ResolutionSizeY=(\d+)", text, re.MULTILINE)
            if w_m and h_m:
                return int(w_m.group(1)), int(h_m.group(1))
        except OSError:
            pass
        return None

    def apply_fortnite_resolution(
        self, width: int, height: int, ini_path: Path | None = None
    ) -> OperationResult:
        target = ini_path or self.default_fortnite_ini_path()
        if not target.exists():
            return OperationResult(
                False,
                f"Fortnite config not found at {target}. Launch Fortnite once first to generate GameUserSettings.ini.",
            )
        bak_path = self.backup_dir / "fortnite_GameUserSettings.ini.bak"
        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            if not bak_path.exists():
                shutil.copy2(target, bak_path)

            was_readonly = not os.access(target, os.W_OK)
            if was_readonly:
                os.chmod(target, 0o666)

            text = target.read_text(encoding="utf-8", errors="replace")
            replacements = {
                "ResolutionSizeX": str(width),
                "ResolutionSizeY": str(height),
                "LastUserConfirmedResolutionSizeX": str(width),
                "LastUserConfirmedResolutionSizeY": str(height),
                "DesiredScreenWidth": str(width),
                "DesiredScreenHeight": str(height),
                "LastUserConfirmedDesiredScreenWidth": str(width),
                "LastUserConfirmedDesiredScreenHeight": str(height),
                "FullscreenMode": "0",
                "LastConfirmedFullscreenMode": "0",
                "PreferredFullscreenMode": "0",
            }
            for key, val in replacements.items():
                pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
                if pattern.search(text):
                    text = pattern.sub(f"{key}={val}", text)
                else:
                    text += f"\n{key}={val}"

            target.write_text(text, encoding="utf-8")
            self.backend.log("INFO", "Fortnite INI", f"Applied {width}x{height} to GameUserSettings.ini")
            return OperationResult(
                True,
                f"Applied {width}x{height} to Fortnite GameUserSettings.ini (original backed up). "
                "Also set matching resolution in NVIDIA/AMD Display Scaling for full-screen stretch.",
            )
        except OSError as exc:
            return OperationResult(False, f"Failed updating Fortnite INI: {exc}")

    def restore_fortnite_ini(self, ini_path: Path | None = None) -> OperationResult:
        target = ini_path or self.default_fortnite_ini_path()
        bak_path = self.backup_dir / "fortnite_GameUserSettings.ini.bak"
        if not bak_path.exists():
            return OperationResult(False, "No Fortnite GameUserSettings.ini backup exists yet.")
        try:
            if target.exists() and not os.access(target, os.W_OK):
                os.chmod(target, 0o666)
            shutil.copy2(bak_path, target)
            return OperationResult(True, "Restored original Fortnite GameUserSettings.ini from backup.")
        except OSError as exc:
            return OperationResult(False, f"Failed restoring Fortnite INI: {exc}")

    # ------------------------------------------------------------------
    # Custom Game .exe CPU High Priority (IFEO) & GPU High Performance
    # ------------------------------------------------------------------
    def list_custom_games(self) -> list[CustomGameEntry]:
        if not self.custom_games_file.exists():
            return []
        try:
            raw = json.loads(self.custom_games_file.read_text(encoding="utf-8"))
            return [CustomGameEntry(**row) for row in raw.get("games", [])]
        except (OSError, json.JSONDecodeError, TypeError):
            return []

    def _save_custom_games(self, games: list[CustomGameEntry]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "games": [
                {
                    "name": g.name,
                    "exe_name": g.exe_name,
                    "exe_path": g.exe_path,
                    "high_cpu_priority": g.high_cpu_priority,
                    "high_gpu_preference": g.high_gpu_preference,
                }
                for g in games
            ]
        }
        tmp = self.custom_games_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.custom_games_file)

    def add_or_update_custom_game(self, entry: CustomGameEntry) -> OperationResult:
        if entry.high_cpu_priority and not self.backend.is_admin():
            return OperationResult(
                False,
                f"Setting IFEO CPU High Priority for {entry.exe_name} requires Administrator privileges.",
            )

        games = [g for g in self.list_custom_games() if g.exe_name.lower() != entry.exe_name.lower()]
        games.append(entry)
        self._save_custom_games(games)

        saved_map = dict(self.backup.get_baseline(self.CUSTOM_BACKUP_KEY) or {})
        ifeo_key = f"{self.IFEO_BASE}\\{entry.exe_name}\\PerfOptions"
        if entry.exe_name.lower() not in saved_map:
            saved_map[entry.exe_name.lower()] = {
                "exe_name": entry.exe_name,
                "exe_path": entry.exe_path,
                "ifeo_key": ifeo_key,
                "cpu_snapshot": serialize_reg_snapshot(
                    self.backend.reg_read("HKLM", ifeo_key, "CpuPriorityClass")
                ),
                "gpu_snapshot": serialize_reg_snapshot(
                    self.backend.reg_read("HKCU", self.GPU_PREFS_KEY, entry.exe_path)
                )
                if entry.exe_path
                else None,
            }
            self.backup.clear_entry(self.CUSTOM_BACKUP_KEY)
            self.backup.capture_baseline(self.CUSTOM_BACKUP_KEY, saved_map)
            self.backup.mark_applied(self.CUSTOM_BACKUP_KEY, True)

        if entry.high_cpu_priority:
            self.backend.reg_write("HKLM", ifeo_key, "CpuPriorityClass", 3, REG_DWORD)
        if entry.high_gpu_preference and entry.exe_path:
            self.backend.reg_write(
                "HKCU", self.GPU_PREFS_KEY, entry.exe_path, "GpuPreference=2;", REG_SZ
            )

        self.backend.log("INFO", "Custom Game", f"Applied priorities for {entry.exe_name}")
        return OperationResult(
            True,
            f"Saved '{entry.name}' ({entry.exe_name}) with "
            f"CPU High={'On' if entry.high_cpu_priority else 'Off'}, "
            f"GPU HighPerf={'On' if entry.high_gpu_preference else 'Off'}.",
        )

    def remove_custom_game(self, exe_name: str) -> OperationResult:
        saved_map = dict(self.backup.get_baseline(self.CUSTOM_BACKUP_KEY) or {})
        key = exe_name.lower()
        info = saved_map.get(key)
        if info:
            if self.backend.is_admin():
                self.backend.reg_restore(
                    "HKLM",
                    info["ifeo_key"],
                    "CpuPriorityClass",
                    deserialize_reg_snapshot(info["cpu_snapshot"]),
                )
            if info.get("gpu_snapshot") and info.get("exe_path"):
                self.backend.reg_restore(
                    "HKCU",
                    self.GPU_PREFS_KEY,
                    info["exe_path"],
                    deserialize_reg_snapshot(info["gpu_snapshot"]),
                )
            del saved_map[key]
            self.backup.clear_entry(self.CUSTOM_BACKUP_KEY)
            if saved_map:
                self.backup.capture_baseline(self.CUSTOM_BACKUP_KEY, saved_map)
                self.backup.mark_applied(self.CUSTOM_BACKUP_KEY, True)

        games = [g for g in self.list_custom_games() if g.exe_name.lower() != key]
        self._save_custom_games(games)
        return OperationResult(True, f"Removed and reverted custom priority flags for '{exe_name}'.")

    def revert_all_custom_priorities(self) -> OperationResult:
        saved_map = dict(self.backup.get_baseline(self.CUSTOM_BACKUP_KEY) or {})
        if not saved_map:
            return OperationResult(True, "No custom game priority overrides to revert.")
        reverted = 0
        for key, info in list(saved_map.items()):
            if self.backend.is_admin():
                self.backend.reg_restore(
                    "HKLM",
                    info["ifeo_key"],
                    "CpuPriorityClass",
                    deserialize_reg_snapshot(info["cpu_snapshot"]),
                )
            if info.get("gpu_snapshot") and info.get("exe_path"):
                self.backend.reg_restore(
                    "HKCU",
                    self.GPU_PREFS_KEY,
                    info["exe_path"],
                    deserialize_reg_snapshot(info["gpu_snapshot"]),
                )
            reverted += 1
        self.backup.clear_entry(self.CUSTOM_BACKUP_KEY)
        return OperationResult(True, f"Reverted priority flags for {reverted} custom game(s).")
