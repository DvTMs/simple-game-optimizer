"""Windows Power, CPU Scheduling, Game Mode, VBS, Debloat, and Startup modules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from core.backup_manager import BackupManager
from core.system_backend import (
    SystemBackend,
    deserialize_reg_snapshot,
    serialize_reg_snapshot,
)
from core.tweak_registry import OperationResult, TweakItem, TweakManager, TweakState

try:
    import winreg
    REG_DWORD = winreg.REG_DWORD
    REG_SZ = winreg.REG_SZ
except ImportError:  # pragma: no cover
    REG_DWORD = 4
    REG_SZ = 1


ULTIMATE_GUID = "e9a42b02-d5df-448d-aa00-03f14749eb61"
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
BALANCED_GUID = "381b4222-f694-41f0-9685-ff5bb260df2e"

SUB_PROCESSOR = "54533251-82be-4824-96c1-47b60b740d00"
CPMINCORES = "0cc5b647-c1df-4637-891a-dec35c318583"

SUB_USB = "2a737441-1930-4402-8d77-b2bebba308a3"
USB_SUSPEND = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"

SUB_PCIE = "501a4d13-42af-4429-9fd1-a8218c268e20"
PCIE_ASPM = "ee12f906-d277-404b-b6da-e5fa1a576df5"

GUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
AC_HEX_RE = re.compile(r"Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", re.IGNORECASE)


@dataclass(slots=True)
class StartupEntry:
    id: str
    hive: str
    subkey: str
    name: str
    command: str
    enabled: bool


def _parse_active_scheme(output: str) -> tuple[str | None, str]:
    m = GUID_RE.search(output or "")
    guid = m.group(1).lower() if m else None
    name_m = re.search(r"\(([^)]+)\)", output or "")
    name = name_m.group(1).strip() if name_m else (guid or "Unknown")
    return guid, name


def _parse_ac_index(output: str) -> int | None:
    m = AC_HEX_RE.search(output or "")
    if not m:
        return None
    return int(m.group(1), 16)


class StartupManager:
    """Lists and reversibly disables/restores HKCU & HKLM Run startup bloatware."""

    STARTUP_LOCATIONS = (
        ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
        ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    )
    BACKUP_KEY = "startup_disabled_entries"

    def __init__(self, backend: SystemBackend, backup: BackupManager) -> None:
        self.backend = backend
        self.backup = backup

    def list_entries(self) -> list[StartupEntry]:
        entries: list[StartupEntry] = []
        seen_ids: set[str] = set()

        for hive, subkey in self.STARTUP_LOCATIONS:
            for name, val, _ in self.backend.reg_enum_values(hive, subkey):
                eid = f"{hive}:{name}"
                seen_ids.add(eid)
                entries.append(
                    StartupEntry(
                        id=eid,
                        hive=hive,
                        subkey=subkey,
                        name=name,
                        command=str(val),
                        enabled=True,
                    )
                )

        saved = self.backup.get_baseline(self.BACKUP_KEY) or {}
        for eid, info in saved.items():
            if eid in seen_ids:
                continue
            entries.append(
                StartupEntry(
                    id=eid,
                    hive=info["hive"],
                    subkey=info["subkey"],
                    name=info["name"],
                    command=info["command"],
                    enabled=False,
                )
            )
        entries.sort(key=lambda e: (not e.enabled, e.name.lower()))
        return entries

    def _get_saved_map(self) -> dict[str, dict[str, Any]]:
        return dict(self.backup.get_baseline(self.BACKUP_KEY) or {})

    def _save_map(self, data: dict[str, dict[str, Any]]) -> None:
        self.backup.clear_entry(self.BACKUP_KEY)
        if data:
            self.backup.capture_baseline(self.BACKUP_KEY, data)
            self.backup.mark_applied(self.BACKUP_KEY, True)

    def disable_entry(self, entry: StartupEntry) -> OperationResult:
        if entry.hive == "HKLM" and not self.backend.is_admin():
            return OperationResult(False, f"Disabling HKLM startup '{entry.name}' requires Admin.")
        snap = self.backend.reg_read(entry.hive, entry.subkey, entry.name)
        if not snap.get("exists"):
            return OperationResult(False, f"Startup entry '{entry.name}' no longer exists.")

        saved = self._get_saved_map()
        saved[entry.id] = {
            "hive": entry.hive,
            "subkey": entry.subkey,
            "name": entry.name,
            "command": str(snap["value"]),
            "snapshot": serialize_reg_snapshot(snap),
        }
        self._save_map(saved)
        ok = self.backend.reg_delete_value(entry.hive, entry.subkey, entry.name)
        if not ok:
            return OperationResult(False, f"Failed to remove startup entry '{entry.name}'.")
        self.backend.log("INFO", "Startup", f"Disabled startup entry: {entry.name}")
        return OperationResult(True, f"Disabled startup entry '{entry.name}' (backed up).")

    def enable_entry(self, entry: StartupEntry) -> OperationResult:
        if entry.hive == "HKLM" and not self.backend.is_admin():
            return OperationResult(False, f"Restoring HKLM startup '{entry.name}' requires Admin.")
        saved = self._get_saved_map()
        info = saved.get(entry.id)
        if not info:
            return OperationResult(False, f"No backup found for startup entry '{entry.name}'.")
        self.backend.reg_restore(info["hive"], info["subkey"], info["name"], info["snapshot"])
        del saved[entry.id]
        self._save_map(saved)
        self.backend.log("INFO", "Startup", f"Restored startup entry: {entry.name}")
        return OperationResult(True, f"Restored startup entry '{entry.name}'.")

    def restore_all(self) -> OperationResult:
        saved = self._get_saved_map()
        if not saved:
            return OperationResult(True, "No disabled startup entries to restore.")
        restored = 0
        failed: list[str] = []
        remaining: dict[str, dict[str, Any]] = {}
        for eid, info in saved.items():
            if info["hive"] == "HKLM" and not self.backend.is_admin():
                failed.append(info["name"])
                remaining[eid] = info
                continue
            try:
                self.backend.reg_restore(
                    info["hive"], info["subkey"], info["name"], info["snapshot"]
                )
                restored += 1
            except Exception:
                failed.append(info["name"])
                remaining[eid] = info
        self._save_map(remaining)
        if failed:
            return OperationResult(
                False,
                f"Restored {restored} startup item(s); skipped Admin-only: {', '.join(failed)}",
            )
        return OperationResult(True, f"Restored {restored} disabled startup entry(ies).")


class SystemTweaks:
    """Registers core Windows FPS, power, virtualization, and latency tweaks."""

    def __init__(
        self,
        backend: SystemBackend,
        backup: BackupManager,
        manager: TweakManager,
    ) -> None:
        self.backend = backend
        self.backup = backup
        self.manager = manager
        self.startup_manager = StartupManager(backend, backup)
        self._register_all()

    def _capture_reg_group(
        self, tweak_id: str, targets: list[tuple[str, str, str]]
    ) -> None:
        if self.backup.has_baseline(tweak_id):
            return
        payload = {}
        for key_id, hive, subkey_and_name in [
            (f"{h}|{s}|{n}", h, (s, n)) for h, s, n in targets
        ]:
            subkey, name = subkey_and_name
            payload[key_id] = {
                "hive": hive,
                "subkey": subkey,
                "name": name,
                "snapshot": serialize_reg_snapshot(self.backend.reg_read(hive, subkey, name)),
            }
        self.backup.capture_baseline(tweak_id, {"registry": payload})

    def _restore_reg_group(self, tweak_id: str) -> OperationResult:
        baseline = self.backup.get_baseline(tweak_id)
        if not baseline or "registry" not in baseline:
            return OperationResult(False, "No backup snapshot recorded for this tweak yet.")
        for item in baseline["registry"].values():
            self.backend.reg_restore(
                item["hive"],
                item["subkey"],
                item["name"],
                deserialize_reg_snapshot(item["snapshot"]),
            )
        self.backup.clear_entry(tweak_id)
        return OperationResult(True, "Restored original registry settings from backup.")

    # ------------------------------------------------------------------
    # 1. Ultimate / High Performance Power Plan
    # ------------------------------------------------------------------
    def _read_power_plan(self) -> TweakState:
        res = self.backend.run_command(["powercfg", "/getactivescheme"])
        if not res.ok:
            return TweakState(False, "Unavailable", error=res.combined_output)
        guid, name = _parse_active_scheme(res.stdout)
        list_res = self.backend.run_command(["powercfg", "/list"])
        lower_list = (list_res.stdout or "").lower()
        is_ult = guid == ULTIMATE_GUID or "ultimate performance" in name.lower()
        is_high = guid == HIGH_PERF_GUID or "high performance" in name.lower()
        if is_ult:
            return TweakState(True, f"Active: Ultimate Performance ({guid})", {"guid": guid, "name": name})
        if is_high and ULTIMATE_GUID not in lower_list:
            return TweakState(True, f"Active: High Performance ({guid})", {"guid": guid, "name": name})
        return TweakState(False, f"Current: {name}", {"guid": guid, "name": name})

    def _apply_power_plan(self) -> OperationResult:
        cur_res = self.backend.run_command(["powercfg", "/getactivescheme"])
        orig_guid, orig_name = _parse_active_scheme(cur_res.stdout)
        if orig_guid:
            self.backup.capture_baseline("ultimate_power_plan", {"guid": orig_guid, "name": orig_name})

        list_res = self.backend.run_command(["powercfg", "/list"])
        all_guids = [g.lower() for g in GUID_RE.findall(list_res.stdout or "")]

        target_guid = None
        if ULTIMATE_GUID in all_guids:
            target_guid = ULTIMATE_GUID
        else:
            dup = self.backend.run_command(["powercfg", "-duplicatescheme", ULTIMATE_GUID])
            m = GUID_RE.search(dup.stdout or "")
            if dup.ok and m:
                target_guid = m.group(1).lower()

        if target_guid:
            act = self.backend.run_command(["powercfg", "/setactive", target_guid])
            if act.ok:
                self.backup.mark_applied("ultimate_power_plan", True)
                return OperationResult(True, f"Activated Ultimate Performance ({target_guid}).")

        # Fallback for Modern Standby (S0ix) systems where Ultimate is restricted
        if HIGH_PERF_GUID not in all_guids:
            self.backend.run_command(["powercfg", "-duplicatescheme", HIGH_PERF_GUID])
        act_hp = self.backend.run_command(["powercfg", "/setactive", HIGH_PERF_GUID])
        if act_hp.ok:
            self.backup.mark_applied("ultimate_power_plan", True)
            return OperationResult(
                True,
                "Ultimate scheme restricted by Modern Standby; activated High Performance instead.",
            )
        return OperationResult(False, f"Could not activate Ultimate or High Performance: {act_hp.combined_output}")

    def _revert_power_plan(self) -> OperationResult:
        base = self.backup.get_baseline("ultimate_power_plan")
        target = (base or {}).get("guid") or BALANCED_GUID
        res = self.backend.run_command(["powercfg", "/setactive", target])
        if not res.ok:
            res = self.backend.run_command(["powercfg", "/setactive", BALANCED_GUID])
        if not res.ok:
            return OperationResult(False, f"Failed to restore power plan: {res.combined_output}")
        self.backup.clear_entry("ultimate_power_plan")
        return OperationResult(True, f"Restored power plan ({target}).")

    # ------------------------------------------------------------------
    # 2. Disable CPU Core Parking
    # ------------------------------------------------------------------
    def _read_core_parking(self) -> TweakState:
        res = self.backend.run_command(
            ["powercfg", "/query", "SCHEME_CURRENT", SUB_PROCESSOR, CPMINCORES]
        )
        if not res.ok:
            return TweakState(False, "Hidden / Unsupported", error=res.combined_output)
        ac_val = _parse_ac_index(res.stdout)
        if ac_val is None:
            return TweakState(False, "Unknown")
        enabled = ac_val >= 100
        return TweakState(
            enabled,
            f"Unparked (Min Cores: {ac_val}%)" if enabled else f"Parked Allowed (Min Cores: {ac_val}%)",
            {"ac": ac_val},
        )

    def _apply_core_parking(self) -> OperationResult:
        state = self._read_core_parking()
        orig_ac = state.raw.get("ac")
        if orig_ac is not None:
            self.backup.capture_baseline("disable_core_parking", {"ac": orig_ac})
        r1 = self.backend.run_command(
            ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PROCESSOR, CPMINCORES, "100"]
        )
        r2 = self.backend.run_command(["powercfg", "/setactive", "SCHEME_CURRENT"])
        if r1.ok and r2.ok:
            self.backup.mark_applied("disable_core_parking", True)
            return OperationResult(True, "CPU Core Parking disabled (100% cores active on AC).")
        return OperationResult(False, r1.combined_output or r2.combined_output)

    def _revert_core_parking(self) -> OperationResult:
        base = self.backup.get_baseline("disable_core_parking")
        orig_ac = (base or {}).get("ac", 10)
        r1 = self.backend.run_command(
            ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PROCESSOR, CPMINCORES, str(orig_ac)]
        )
        r2 = self.backend.run_command(["powercfg", "/setactive", "SCHEME_CURRENT"])
        if r1.ok and r2.ok:
            self.backup.clear_entry("disable_core_parking")
            return OperationResult(True, f"Restored CPU Core Parking min cores to {orig_ac}%.")
        return OperationResult(False, r1.combined_output or r2.combined_output)

    # ------------------------------------------------------------------
    # 3. Disable USB Selective Suspend & PCIe Link State Power Management
    # ------------------------------------------------------------------
    def _read_usb_pcie(self) -> TweakState:
        r_usb = self.backend.run_command(
            ["powercfg", "/query", "SCHEME_CURRENT", SUB_USB, USB_SUSPEND]
        )
        r_pcie = self.backend.run_command(
            ["powercfg", "/query", "SCHEME_CURRENT", SUB_PCIE, PCIE_ASPM]
        )
        usb_ac = _parse_ac_index(r_usb.stdout) if r_usb.ok else None
        pcie_ac = _parse_ac_index(r_pcie.stdout) if r_pcie.ok else None
        if usb_ac is None and pcie_ac is None:
            return TweakState(False, "Unavailable")
        usb_off = usb_ac == 0 if usb_ac is not None else True
        pcie_off = pcie_ac == 0 if pcie_ac is not None else True
        enabled = usb_off and pcie_off
        txt = f"USB Suspend: {'Off' if usb_off else 'On'} | PCIe ASPM: {'Off' if pcie_off else 'On'}"
        return TweakState(enabled, txt, {"usb_ac": usb_ac, "pcie_ac": pcie_ac})

    def _apply_usb_pcie(self) -> OperationResult:
        state = self._read_usb_pcie()
        self.backup.capture_baseline(
            "disable_usb_pcie_power_saving",
            {
                "usb_ac": state.raw.get("usb_ac", 1),
                "pcie_ac": state.raw.get("pcie_ac", 1),
            },
        )
        errs: list[str] = []
        r1 = self.backend.run_command(
            ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_USB, USB_SUSPEND, "0"]
        )
        if not r1.ok:
            errs.append(r1.combined_output)
        r2 = self.backend.run_command(
            ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PCIE, PCIE_ASPM, "0"]
        )
        if not r2.ok:
            errs.append(r2.combined_output)
        self.backend.run_command(["powercfg", "/setactive", "SCHEME_CURRENT"])
        if len(errs) == 2:
            return OperationResult(False, "; ".join(errs))
        self.backup.mark_applied("disable_usb_pcie_power_saving", True)
        return OperationResult(True, "Disabled USB Selective Suspend and PCIe Link State Power Management.")

    def _revert_usb_pcie(self) -> OperationResult:
        base = self.backup.get_baseline("disable_usb_pcie_power_saving") or {}
        usb_val = base.get("usb_ac")
        pcie_val = base.get("pcie_ac")
        if usb_val is not None:
            self.backend.run_command(
                ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_USB, USB_SUSPEND, str(usb_val)]
            )
        if pcie_val is not None:
            self.backend.run_command(
                ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", SUB_PCIE, PCIE_ASPM, str(pcie_val)]
            )
        self.backend.run_command(["powercfg", "/setactive", "SCHEME_CURRENT"])
        self.backup.clear_entry("disable_usb_pcie_power_saving")
        return OperationResult(True, "Restored original USB & PCIe power management settings.")

    # ------------------------------------------------------------------
    # 4. Win32PrioritySeparation
    # ------------------------------------------------------------------
    PRIORITY_KEY = r"SYSTEM\CurrentControlSet\Control\PriorityControl"

    def _read_priority_sep(self) -> TweakState:
        snap = self.backend.reg_read("HKLM", self.PRIORITY_KEY, "Win32PrioritySeparation")
        val = snap.get("value") if snap.get("exists") else None
        if val is None:
            return TweakState(False, "Not Set", {"value": None})
        is_opt = int(val) in (0x26, 0x28)
        return TweakState(
            is_opt,
            f"0x{int(val):02X} ({'Gaming Foreground Boost' if is_opt else 'Default/Custom'})",
            {"value": int(val)},
        )

    def _apply_priority_sep(self) -> OperationResult:
        self._capture_reg_group(
            "win32_priority_separation",
            [("HKLM", self.PRIORITY_KEY, "Win32PrioritySeparation")],
        )
        self.backend.reg_write("HKLM", self.PRIORITY_KEY, "Win32PrioritySeparation", 0x26, REG_DWORD)
        self.backup.mark_applied("win32_priority_separation", True)
        return OperationResult(True, "Set Win32PrioritySeparation to 0x26 (Short, Variable, High Foreground Boost).")

    # ------------------------------------------------------------------
    # 5. Windows Game Mode
    # ------------------------------------------------------------------
    GAMEBAR_KEY = r"Software\Microsoft\GameBar"

    def _read_game_mode(self) -> TweakState:
        auto = self.backend.reg_read("HKCU", self.GAMEBAR_KEY, "AutoGameModeEnabled")
        allow = self.backend.reg_read("HKCU", self.GAMEBAR_KEY, "AllowAutoGameMode")
        # Windows 11 enables Game Mode by default if AllowAutoGameMode != 0 and AutoGameModeEnabled != 0
        enabled = (auto.get("value", 1) == 1) and (allow.get("value", 1) != 0)
        return TweakState(enabled, "Enabled" if enabled else "Disabled", {"auto": auto, "allow": allow})

    def _apply_game_mode(self) -> OperationResult:
        self._capture_reg_group(
            "windows_game_mode",
            [
                ("HKCU", self.GAMEBAR_KEY, "AutoGameModeEnabled"),
                ("HKCU", self.GAMEBAR_KEY, "AllowAutoGameMode"),
            ],
        )
        self.backend.reg_write("HKCU", self.GAMEBAR_KEY, "AutoGameModeEnabled", 1, REG_DWORD)
        self.backend.reg_write("HKCU", self.GAMEBAR_KEY, "AllowAutoGameMode", 1, REG_DWORD)
        self.backup.mark_applied("windows_game_mode", True)
        return OperationResult(True, "Windows Game Mode enabled.")

    # ------------------------------------------------------------------
    # 6. Hardware-Accelerated GPU Scheduling (HAGS)
    # ------------------------------------------------------------------
    GFX_DRIVERS_KEY = r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers"

    def _read_hags(self) -> TweakState:
        snap = self.backend.reg_read("HKLM", self.GFX_DRIVERS_KEY, "HwSchMode")
        val = snap.get("value") if snap.get("exists") else None
        enabled = val == 2
        txt = "Enabled (HwSchMode=2)" if enabled else (f"Disabled (HwSchMode={val})" if val is not None else "Unsupported / Default")
        return TweakState(enabled, txt, {"value": val})

    def _apply_hags(self) -> OperationResult:
        self._capture_reg_group("hags_toggle", [("HKLM", self.GFX_DRIVERS_KEY, "HwSchMode")])
        self.backend.reg_write("HKLM", self.GFX_DRIVERS_KEY, "HwSchMode", 2, REG_DWORD)
        self.backup.mark_applied("hags_toggle", True)
        return OperationResult(
            True,
            "Enabled Hardware-Accelerated GPU Scheduling (HwSchMode=2). Reboot required.",
            requires_reboot=True,
        )

    # ------------------------------------------------------------------
    # 7. Core Isolation / Memory Integrity & VBS (Caution)
    # ------------------------------------------------------------------
    HVCI_KEY = r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity"
    DG_KEY = r"SYSTEM\CurrentControlSet\Control\DeviceGuard"

    def _read_vbs(self) -> TweakState:
        hvci = self.backend.reg_read("HKLM", self.HVCI_KEY, "Enabled")
        vbs = self.backend.reg_read("HKLM", self.DG_KEY, "EnableVirtualizationBasedSecurity")
        hvci_val = hvci.get("value")
        vbs_val = vbs.get("value")
        disabled = (hvci_val == 0) and (vbs_val == 0)
        if disabled:
            status = "Disabled (Low Latency / Max CPU FPS)"
        else:
            status = f"Active / Default (HVCI={hvci_val}, VBS={vbs_val})"
        return TweakState(disabled, status, {"hvci": hvci_val, "vbs": vbs_val})

    def _apply_vbs(self) -> OperationResult:
        self._capture_reg_group(
            "disable_core_isolation_vbs",
            [
                ("HKLM", self.HVCI_KEY, "Enabled"),
                ("HKLM", self.DG_KEY, "EnableVirtualizationBasedSecurity"),
            ],
        )
        self.backend.reg_write("HKLM", self.HVCI_KEY, "Enabled", 0, REG_DWORD)
        self.backend.reg_write("HKLM", self.DG_KEY, "EnableVirtualizationBasedSecurity", 0, REG_DWORD)
        self.backup.mark_applied("disable_core_isolation_vbs", True)
        return OperationResult(
            True,
            "Disabled Core Isolation (HVCI) & VBS. Reboot required to take effect.",
            requires_reboot=True,
        )

    # ------------------------------------------------------------------
    # 8. Disable Xbox Game Bar / GameDVR Recording
    # ------------------------------------------------------------------
    GAMECFG_KEY = r"System\GameConfigStore"
    GAMEDVR_USER_KEY = r"Software\Microsoft\Windows\CurrentVersion\GameDVR"
    GAMEDVR_POL_KEY = r"SOFTWARE\Policies\Microsoft\Windows\GameDVR"

    def _read_gamedvr(self) -> TweakState:
        s1 = self.backend.reg_read("HKCU", self.GAMECFG_KEY, "GameDVR_Enabled")
        s2 = self.backend.reg_read("HKCU", self.GAMEDVR_USER_KEY, "AppCaptureEnabled")
        disabled = (s1.get("value") == 0) and (s2.get("value") == 0)
        return TweakState(disabled, "GameDVR Disabled" if disabled else "GameDVR Enabled", {})

    def _apply_gamedvr(self) -> OperationResult:
        targets = [
            ("HKCU", self.GAMECFG_KEY, "GameDVR_Enabled"),
            ("HKCU", self.GAMEDVR_USER_KEY, "AppCaptureEnabled"),
            ("HKCU", self.GAMEDVR_USER_KEY, "AudioCaptureEnabled"),
        ]
        if self.backend.is_admin():
            targets.append(("HKLM", self.GAMEDVR_POL_KEY, "AllowGameDVR"))
        self._capture_reg_group("disable_gamedvr", targets)
        self.backend.reg_write("HKCU", self.GAMECFG_KEY, "GameDVR_Enabled", 0, REG_DWORD)
        self.backend.reg_write("HKCU", self.GAMEDVR_USER_KEY, "AppCaptureEnabled", 0, REG_DWORD)
        self.backend.reg_write("HKCU", self.GAMEDVR_USER_KEY, "AudioCaptureEnabled", 0, REG_DWORD)
        if self.backend.is_admin():
            self.backend.reg_write("HKLM", self.GAMEDVR_POL_KEY, "AllowGameDVR", 0, REG_DWORD)
        self.backup.mark_applied("disable_gamedvr", True)
        return OperationResult(True, "Disabled Xbox Game Bar background recording (GameDVR).")

    # ------------------------------------------------------------------
    # 9. Disable Sticky Keys / Filter Keys / Toggle Keys Prompts
    # ------------------------------------------------------------------
    STICKY_KEY = r"Control Panel\Accessibility\StickyKeys"
    FILTER_KEY = r"Control Panel\Accessibility\Keyboard Response"
    TOGGLE_KEY = r"Control Panel\Accessibility\ToggleKeys"

    def _read_accessibility_keys(self) -> TweakState:
        s = self.backend.reg_read("HKCU", self.STICKY_KEY, "Flags").get("value")
        f = self.backend.reg_read("HKCU", self.FILTER_KEY, "Flags").get("value")
        t = self.backend.reg_read("HKCU", self.TOGGLE_KEY, "Flags").get("value")
        disabled = str(s) == "506" and str(f) == "122" and str(t) == "58"
        return TweakState(
            disabled,
            "All Prompts Disabled" if disabled else f"Sticky={s}, Filter={f}, Toggle={t}",
            {},
        )

    def _apply_accessibility_keys(self) -> OperationResult:
        self._capture_reg_group(
            "disable_accessibility_keys",
            [
                ("HKCU", self.STICKY_KEY, "Flags"),
                ("HKCU", self.FILTER_KEY, "Flags"),
                ("HKCU", self.TOGGLE_KEY, "Flags"),
            ],
        )
        self.backend.reg_write("HKCU", self.STICKY_KEY, "Flags", "506", REG_SZ)
        self.backend.reg_write("HKCU", self.FILTER_KEY, "Flags", "122", REG_SZ)
        self.backend.reg_write("HKCU", self.TOGGLE_KEY, "Flags", "58", REG_SZ)
        self.backup.mark_applied("disable_accessibility_keys", True)
        return OperationResult(True, "Disabled Sticky Keys, Filter Keys, and Toggle Keys hotkey prompts.")

    # ------------------------------------------------------------------
    # 10. Disable Windows Transparency Effects
    # ------------------------------------------------------------------
    PERS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

    def _read_transparency(self) -> TweakState:
        snap = self.backend.reg_read("HKCU", self.PERS_KEY, "EnableTransparency")
        disabled = snap.get("exists") and snap.get("value") == 0
        return TweakState(disabled, "Transparency Off" if disabled else "Transparency On", {})

    def _apply_transparency(self) -> OperationResult:
        self._capture_reg_group(
            "disable_transparency_effects",
            [("HKCU", self.PERS_KEY, "EnableTransparency")],
        )
        self.backend.reg_write("HKCU", self.PERS_KEY, "EnableTransparency", 0, REG_DWORD)
        self.backup.mark_applied("disable_transparency_effects", True)
        return OperationResult(True, "Disabled Windows Transparency Effects.")

    # ------------------------------------------------------------------
    # 11. Disable Unnecessary Background Apps
    # ------------------------------------------------------------------
    BG_APPS_KEY = r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications"
    SEARCH_BG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Search"

    def _read_background_apps(self) -> TweakState:
        s1 = self.backend.reg_read("HKCU", self.BG_APPS_KEY, "GlobalUserDisabled")
        s2 = self.backend.reg_read("HKCU", self.SEARCH_BG_KEY, "BackgroundAppGlobalToggle")
        disabled = (s1.get("value") == 1) and (s2.get("value") == 0)
        return TweakState(disabled, "Background Apps Disabled" if disabled else "Background Apps Allowed", {})

    def _apply_background_apps(self) -> OperationResult:
        self._capture_reg_group(
            "disable_background_apps",
            [
                ("HKCU", self.BG_APPS_KEY, "GlobalUserDisabled"),
                ("HKCU", self.SEARCH_BG_KEY, "BackgroundAppGlobalToggle"),
            ],
        )
        self.backend.reg_write("HKCU", self.BG_APPS_KEY, "GlobalUserDisabled", 1, REG_DWORD)
        self.backend.reg_write("HKCU", self.SEARCH_BG_KEY, "BackgroundAppGlobalToggle", 0, REG_DWORD)
        self.backup.mark_applied("disable_background_apps", True)
        return OperationResult(True, "Disabled unnecessary UWP/store background apps.")

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def _register_all(self) -> None:
        items = [
            TweakItem(
                id="ultimate_power_plan",
                name="Ultimate Performance Power Plan",
                category="System",
                subcategory="Power & CPU Scheduling",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                description="Unlocks and activates Windows Ultimate Performance (or High Performance on Modern Standby laptops) to eliminate aggressive CPU frequency downclocking.",
                what_it_does="Switches Windows from Balanced power saving to the hidden Ultimate Performance plan (or High Performance on laptops), keeping CPU boost clocks ready instead of constantly ramping down.",
                example="In Fortnite or Warzone, your CPU stays near boost frequency when rotating quickly instead of dipping clocks between fights and causing sudden micro-stutters.",
                technical_details="Runs powercfg -duplicatescheme e9a42b02-d5df-448d-aa00-03f14749eb61 and sets it active; falls back to High Performance (8c5e7fda-...) if S0ix blocks Ultimate.",
                read_fn=self._read_power_plan,
                apply_fn=self._apply_power_plan,
                revert_fn=self._revert_power_plan,
            ),
            TweakItem(
                id="disable_core_parking",
                name="Disable CPU Core Parking",
                category="System",
                subcategory="Power & CPU Scheduling",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                description="Keeps 100% of CPU cores unparked on AC power so frame bursts and anti-cheat threads never wait for a sleeping core to wake up, improving 1% lows.",
                what_it_does="Stops Windows from putting idle CPU cores to sleep while plugged into wall power, keeping 100% of cores awake and ready to accept game threads instantly.",
                example="When a heavy explosion or 40-player endgame build fight spawns sudden CPU threads, cores respond immediately instead of taking milliseconds to wake up—tightening 1% low FPS.",
                technical_details="Sets powercfg SUB_PROCESSOR CPMINCORES AC value to 100 on the active scheme.",
                read_fn=self._read_core_parking,
                apply_fn=self._apply_core_parking,
                revert_fn=self._revert_core_parking,
            ),
            TweakItem(
                id="disable_usb_pcie_power_saving",
                name="Disable USB & PCIe Power Saving",
                category="System",
                subcategory="Power & CPU Scheduling",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                description="Disables USB Selective Suspend (prevents mouse/keyboard/headset micro-stutter) and PCIe Link State Power Management (prevents GPU bus downclocking).",
                what_it_does="Turns off Windows sleep states for USB ports and the PCIe bus so your peripherals and graphics card stay at full link speed continuously.",
                example="Prevents your high-polling-rate gaming mouse (1000–8000 Hz) or USB headset from briefly hitching, and keeps your GPU's PCIe link from downclocking mid-match.",
                technical_details="Sets USB Selective Suspend (48e6b7a6-...) and PCIe ASPM (ee12f906-...) AC index to 0 via powercfg.",
                read_fn=self._read_usb_pcie,
                apply_fn=self._apply_usb_pcie,
                revert_fn=self._revert_usb_pcie,
            ),
            TweakItem(
                id="win32_priority_separation",
                name="Optimize Foreground CPU Scheduling",
                category="System",
                subcategory="Power & CPU Scheduling",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                description="Configures Win32PrioritySeparation to 0x26 for short, variable quantum intervals with maximum foreground priority boost for your active game window.",
                what_it_does="Tells the Windows CPU scheduler to give shorter, more responsive time slices and extra priority to whichever window you currently have in the foreground.",
                example="When Discord, Chrome, or a launcher updates in the background while you play Valorant or Apex, Windows prioritizes your active game window so aiming feels snappier.",
                technical_details=r"HKLM\SYSTEM\CurrentControlSet\Control\PriorityControl -> Win32PrioritySeparation = 0x26 (38).",
                read_fn=self._read_priority_sep,
                apply_fn=self._apply_priority_sep,
                revert_fn=lambda: self._restore_reg_group("win32_priority_separation"),
            ),
            TweakItem(
                id="windows_game_mode",
                name="Enable Windows Game Mode",
                category="System",
                subcategory="Game Mode & Virtualization",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                description="Ensures Windows Game Mode is active so Windows Update restarts and background maintenance pause while gaming.",
                what_it_does="Turns on Windows' built-in Game Mode so background Windows Updates, driver installs, and maintenance notifications pause automatically while a game is running.",
                example="Stops Windows Update from starting a background download or reboot prompt in the middle of a ranked match.",
                technical_details=r"HKCU\Software\Microsoft\GameBar -> AutoGameModeEnabled=1, AllowAutoGameMode=1.",
                read_fn=self._read_game_mode,
                apply_fn=self._apply_game_mode,
                revert_fn=lambda: self._restore_reg_group("windows_game_mode"),
            ),
            TweakItem(
                id="hags_toggle",
                name="Hardware-Accelerated GPU Scheduling (HAGS)",
                category="System",
                subcategory="Game Mode & Virtualization",
                risk="Caution",
                requires_admin=True,
                requires_reboot=True,
                description="Allows the GPU to manage its own VRAM scheduling directly. Required for DLSS 3/4 Frame Generation; test 1% lows on older GPUs before keeping enabled.",
                what_it_does="Moves video memory scheduling work off the CPU onto the GPU's own dedicated scheduling processor (takes effect after restarting Windows).",
                example="Unlocks DLSS 3/4 Frame Generation on RTX 40/50 cards and can shave CPU overhead in heavy DX12 games like GTA V Enhanced or Warzone (revert if OBS capture or an older GPU feels less smooth).",
                technical_details=r"HKLM\SYSTEM\CurrentControlSet\Control\GraphicsDrivers -> HwSchMode = 2 (Reboot required).",
                read_fn=self._read_hags,
                apply_fn=self._apply_hags,
                revert_fn=lambda: self._restore_reg_group("hags_toggle"),
            ),
            TweakItem(
                id="disable_core_isolation_vbs",
                name="Disable Core Isolation (Memory Integrity / VBS)",
                category="System",
                subcategory="Game Mode & Virtualization",
                risk="Caution",
                requires_admin=True,
                requires_reboot=True,
                description="Removes hypervisor virtualization overhead (5-15% CPU FPS gain in CPU-bound games). CAUTION: Reduces kernel-level security protection; note Vanguard/FACEIT may have specific HVCI requirements.",
                what_it_does="Turns off Windows' virtualization-based kernel sandbox (Memory Integrity / VBS) so the CPU no longer spends cycles translating instructions through a hypervisor (requires reboot).",
                example="In CPU-limited games like Fortnite, Valorant, or GTA V, FPS can climb by ~5–15%—at the trade-off of slightly lower OS kernel isolation (note: check if your anti-cheat requires HVCI enabled).",
                technical_details=r"Sets HVCI Enabled=0 and DeviceGuard EnableVirtualizationBasedSecurity=0 (Reboot required).",
                read_fn=self._read_vbs,
                apply_fn=self._apply_vbs,
                revert_fn=lambda: self._restore_reg_group("disable_core_isolation_vbs"),
            ),
            TweakItem(
                id="disable_gamedvr",
                name="Disable Xbox Game Bar & GameDVR Recording",
                category="System",
                subcategory="Debloat & Input Latency",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                description="Stops silent background video buffering/overlays from Xbox GameDVR that add input lag and eat VRAM/encoder headroom.",
                what_it_does="Disables Xbox Game Bar's silent background replay buffer and capture hooks so Windows isn't constantly recording gameplay into memory/VRAM.",
                example="Frees GPU video-encoder cycles and removes an extra overlay hook, lowering frame-time spikes when tabbing in/out of games.",
                technical_details="Sets GameDVR_Enabled=0, AppCaptureEnabled=0, AudioCaptureEnabled=0 (and policy AllowGameDVR=0 when elevated).",
                read_fn=self._read_gamedvr,
                apply_fn=self._apply_gamedvr,
                revert_fn=lambda: self._restore_reg_group("disable_gamedvr"),
            ),
            TweakItem(
                id="disable_accessibility_keys",
                name="Disable Sticky Keys & Filter Keys Prompts",
                category="System",
                subcategory="Debloat & Input Latency",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                description="Prevents Windows from minimizing your game with a Sticky Keys popup when rapidly pressing Shift, Ctrl, or Alt.",
                what_it_does="Turns off the Windows shortcut popups for Sticky Keys (5x Shift), Filter Keys (hold Right Shift), and Toggle Keys while keeping normal typing unaffected.",
                example="Rapidly tapping Shift to crouch-spam or sprint in Fortnite/Minecraft will no longer minimize your game with a loud beep and a 'Do you want to turn on Sticky Keys?' dialog.",
                technical_details=r"HKCU\Control Panel\Accessibility\{StickyKeys,Keyboard Response,ToggleKeys}\Flags -> 506/122/58.",
                read_fn=self._read_accessibility_keys,
                apply_fn=self._apply_accessibility_keys,
                revert_fn=lambda: self._restore_reg_group("disable_accessibility_keys"),
            ),
            TweakItem(
                id="disable_transparency_effects",
                name="Disable Windows Transparency Effects",
                category="System",
                subcategory="Debloat & Input Latency",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                description="Removes DWM acrylic/mica blur compositing overhead, freeing GPU cycles for borderless-windowed games.",
                what_it_does="Switches Windows taskbar, Start menu, and window backgrounds from blurred translucent acrylic/mica glass to clean solid colors.",
                example="Reduces Desktop Window Manager (DWM) GPU compositing work, helping borderless-windowed games keep slightly steadier frame pacing.",
                technical_details=r"HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize -> EnableTransparency=0.",
                read_fn=self._read_transparency,
                apply_fn=self._apply_transparency,
                revert_fn=lambda: self._restore_reg_group("disable_transparency_effects"),
            ),
            TweakItem(
                id="disable_background_apps",
                name="Disable Background Store Apps",
                category="System",
                subcategory="Debloat & Input Latency",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                description="Prevents UWP/Microsoft Store apps from waking CPU cores and consuming RAM/network bandwidth in the background.",
                what_it_does="Stops Microsoft Store / UWP apps (Weather, News, Mail, Widgets, etc.) from waking up silently in the background to sync data.",
                example="Prevents background Store apps from randomly chewing CPU and RAM while you are playing a memory-heavy title like Warzone or GTA.",
                technical_details=r"HKCU\...\BackgroundAccessApplications\GlobalUserDisabled=1 & Search\BackgroundAppGlobalToggle=0.",
                read_fn=self._read_background_apps,
                apply_fn=self._apply_background_apps,
                revert_fn=lambda: self._restore_reg_group("disable_background_apps"),
            ),
        ]
        for item in items:
            self.manager.register(item)

        self.manager.register_extra_undo(
            "Startup Entries", self.startup_manager.restore_all
        )
