"""GPU auto-detection (WMI + Registry fallback), ReBAR/SAM check, NVIDIA DRS & AMD tweaks."""

from __future__ import annotations

import ctypes
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.backup_manager import BackupManager
from core.cleanup_manager import CleanupManager, CleanupReport, CleanupTarget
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


DISPLAY_CLASS_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"

# NVIDIA DRS Setting IDs
NV_SETTING_POWER_MGMT = 0x1057EB71         # 1 = Prefer Maximum Performance, 5 = Normal/Optimal
NV_SETTING_LOW_LATENCY = 0x007BA09E        # Maximum pre-rendered frames (1 = Low Latency On)
NV_SETTING_ULTRA_LOW_LATENCY = 0x0005F543  # Ultra Low Latency flag (1 = Ultra)
NV_SETTING_TEX_FILTER_QUAL = 0x00CE2691    # 0x00=Quality, 0x0A=Perf, 0x14=High Performance
NV_SETTING_SHADER_CACHE = 0x00AC8497       # 0x00002800 = 10GB (10240 MB), 0xFFFFFFFF = Unlimited

LOW_LATENCY_MODES = {"Off": 0, "On": 1, "Ultra": 2}
SHADER_CACHE_MODES = {"Driver Default": None, "10 GB": 0x00002800, "Unlimited": 0xFFFFFFFF}


@dataclass(slots=True)
class GpuInfo:
    name: str
    vendor: str  # "NVIDIA" | "AMD" | "Intel" | "Unknown"
    driver_version: str
    pnp_device_id: str
    vram_mb: int = 0
    registry_subkey: str = ""


@dataclass(slots=True)
class RebarStatus:
    status: str  # "Enabled" | "Disabled" | "Unknown"
    detail: str


def _classify_vendor(text: str) -> str:
    low = (text or "").lower()
    if "nvidia" in low or "ven_10de" in low:
        return "NVIDIA"
    if "amd" in low or "radeon" in low or "advanced micro devices" in low or "ati " in low or "ven_1002" in low:
        return "AMD"
    if "intel" in low or "ven_8086" in low:
        return "Intel"
    return "Unknown"


def pick_primary_gpu(gpus: list[GpuInfo]) -> GpuInfo | None:
    """Prefer discrete NVIDIA or AMD GPU over integrated Intel/Microsoft Basic Display."""
    if not gpus:
        return None
    priority = {"NVIDIA": 0, "AMD": 1, "Intel": 2, "Unknown": 3}
    ranked = sorted(gpus, key=lambda g: (priority.get(g.vendor, 9), -g.vram_mb))
    return ranked[0]


# ---------------------------------------------------------------------------
# NVAPI Direct Driver Settings (nvapi64.dll) — exact 12,320-byte NVDRS_SETTING_V1
# ---------------------------------------------------------------------------
class _NVDRS_VALUE_UNION(ctypes.Union):
    _fields_ = [
        ("dwordValue", ctypes.c_uint32),
        ("binaryValue", ctypes.c_ubyte * 4100),
        ("wszValue", ctypes.c_wchar * 2048),
    ]


class NVDRS_SETTING_V1(ctypes.Structure):
    _pack_ = 8
    _fields_ = [
        ("version", ctypes.c_uint32),
        ("settingName", ctypes.c_wchar * 2048),
        ("settingId", ctypes.c_uint32),
        ("settingType", ctypes.c_uint32),
        ("settingLocation", ctypes.c_uint32),
        ("isCurrentPredefined", ctypes.c_uint32),
        ("isPredefinedValid", ctypes.c_uint32),
        ("predefinedValue", _NVDRS_VALUE_UNION),
        ("currentValue", _NVDRS_VALUE_UNION),
    ]


def _make_nvapi_version(struct_cls: type[ctypes.Structure], version: int = 1) -> int:
    return ctypes.sizeof(struct_cls) | (version << 16)


class NvApiDrsClient:
    """Lightweight ctypes wrapper around nvapi64.dll DRS (Driver Settings) API."""

    ID_INITIALIZE = 0x0150E828
    ID_UNLOAD = 0xD22BDD7E
    ID_DRS_CREATE_SESSION = 0x0694D52E
    ID_DRS_DESTROY_SESSION = 0xDAD9CFF8
    ID_DRS_LOAD_SETTINGS = 0x375DBD6B
    ID_DRS_SAVE_SETTINGS = 0xFCBC7E14
    ID_DRS_GET_BASE_PROFILE = 0xDA8466A0
    ID_DRS_GET_SETTING = 0x73BF8338
    ID_DRS_SET_SETTING = 0x577DD202
    ID_DRS_RESTORE_DEFAULT_SETTING = 0x53F0381E
    ID_DRS_DELETE_PROFILE_SETTING = 0xE4A26362
    ID_DRS_RESTORE_ALL_DEFAULTS = 0x5927B094
    NVAPI_SETTING_NOT_FOUND = -160

    def __init__(self) -> None:
        self._dll = None
        self._qi = None

    def available(self) -> bool:
        try:
            self._load()
            return True
        except Exception:
            return False

    def _load(self) -> None:
        if self._dll is not None:
            return
        dll = ctypes.WinDLL("nvapi64.dll")
        qi = dll.nvapi_QueryInterface
        qi.argtypes = [ctypes.c_uint32]
        qi.restype = ctypes.c_void_p
        self._dll = dll
        self._qi = qi

    def _fn(self, func_id: int, restype: Any, argtypes: list[Any]) -> Any:
        self._load()
        ptr = self._qi(func_id)
        if not ptr:
            raise RuntimeError(f"nvapi_QueryInterface returned NULL for 0x{func_id:08X}")
        return ctypes.CFUNCTYPE(restype, *argtypes)(ptr)

    def _open_base_profile(self) -> tuple[Any, Any, Any, Any]:
        init_fn = self._fn(self.ID_INITIALIZE, ctypes.c_int32, [])
        unload_fn = self._fn(self.ID_UNLOAD, ctypes.c_int32, [])
        create_sess = self._fn(self.ID_DRS_CREATE_SESSION, ctypes.c_int32, [ctypes.POINTER(ctypes.c_void_p)])
        destroy_sess = self._fn(self.ID_DRS_DESTROY_SESSION, ctypes.c_int32, [ctypes.c_void_p])
        load_settings = self._fn(self.ID_DRS_LOAD_SETTINGS, ctypes.c_int32, [ctypes.c_void_p])
        get_base = self._fn(
            self.ID_DRS_GET_BASE_PROFILE,
            ctypes.c_int32,
            [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
        )

        rc = init_fn()
        if rc != 0:
            raise RuntimeError(f"NvAPI_Initialize failed ({rc})")

        h_session = ctypes.c_void_p()
        rc = create_sess(ctypes.byref(h_session))
        if rc != 0:
            unload_fn()
            raise RuntimeError(f"NvAPI_DRS_CreateSession failed ({rc})")

        rc = load_settings(h_session)
        if rc != 0:
            destroy_sess(h_session)
            unload_fn()
            raise RuntimeError(f"NvAPI_DRS_LoadSettings failed ({rc})")

        h_profile = ctypes.c_void_p()
        rc = get_base(h_session, ctypes.byref(h_profile))
        if rc != 0:
            destroy_sess(h_session)
            unload_fn()
            raise RuntimeError(f"NvAPI_DRS_GetBaseProfile failed ({rc})")

        return h_session, h_profile, destroy_sess, unload_fn

    def get_dword_setting(self, setting_id: int) -> dict[str, Any]:
        """Read global base-profile DWORD setting. Returns {'exists', 'value', 'is_predefined'}."""
        h_sess, h_prof, destroy_sess, unload_fn = self._open_base_profile()
        try:
            get_setting = self._fn(
                self.ID_DRS_GET_SETTING,
                ctypes.c_int32,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(NVDRS_SETTING_V1)],
            )
            setting = NVDRS_SETTING_V1()
            setting.version = _make_nvapi_version(NVDRS_SETTING_V1, 1)
            rc = get_setting(h_sess, h_prof, setting_id, ctypes.byref(setting))
            if rc == self.NVAPI_SETTING_NOT_FOUND:
                return {"exists": False, "value": None, "is_predefined": True}
            if rc != 0:
                raise RuntimeError(f"NvAPI_DRS_GetSetting failed ({rc})")
            return {
                "exists": True,
                "value": int(setting.currentValue.dwordValue),
                "is_predefined": bool(setting.isCurrentPredefined),
            }
        finally:
            destroy_sess(h_sess)
            unload_fn()

    def set_dword_setting(self, setting_id: int, value: int) -> None:
        """Write and persist a global base-profile DWORD setting."""
        h_sess, h_prof, destroy_sess, unload_fn = self._open_base_profile()
        try:
            set_setting = self._fn(
                self.ID_DRS_SET_SETTING,
                ctypes.c_int32,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(NVDRS_SETTING_V1)],
            )
            save_settings = self._fn(self.ID_DRS_SAVE_SETTINGS, ctypes.c_int32, [ctypes.c_void_p])

            setting = NVDRS_SETTING_V1()
            setting.version = _make_nvapi_version(NVDRS_SETTING_V1, 1)
            setting.settingId = setting_id
            setting.settingType = 0  # NVDRS_DWORD_TYPE
            setting.isCurrentPredefined = 0
            setting.currentValue.dwordValue = int(value) & 0xFFFFFFFF

            rc = set_setting(h_sess, h_prof, ctypes.byref(setting))
            if rc != 0:
                raise RuntimeError(f"NvAPI_DRS_SetSetting failed ({rc})")
            rc = save_settings(h_sess)
            if rc != 0:
                raise RuntimeError(f"NvAPI_DRS_SaveSettings failed ({rc})")
        finally:
            destroy_sess(h_sess)
            unload_fn()

    def restore_default_setting(self, setting_id: int) -> None:
        """Restore a global base-profile setting to its NVIDIA driver default."""
        h_sess, h_prof, destroy_sess, unload_fn = self._open_base_profile()
        try:
            restore_fn = self._fn(
                self.ID_DRS_RESTORE_DEFAULT_SETTING,
                ctypes.c_int32,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32],
            )
            delete_fn = self._fn(
                self.ID_DRS_DELETE_PROFILE_SETTING,
                ctypes.c_int32,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32],
            )
            save_settings = self._fn(self.ID_DRS_SAVE_SETTINGS, ctypes.c_int32, [ctypes.c_void_p])

            rc = restore_fn(h_sess, h_prof, setting_id)
            if rc not in (0, self.NVAPI_SETTING_NOT_FOUND):
                rc = delete_fn(h_sess, h_prof, setting_id)
                if rc not in (0, self.NVAPI_SETTING_NOT_FOUND):
                    raise RuntimeError(f"NvAPI_DRS_RestoreProfileDefaultSetting failed ({rc})")
            rc = save_settings(h_sess)
            if rc != 0:
                raise RuntimeError(f"NvAPI_DRS_SaveSettings failed ({rc})")
        finally:
            destroy_sess(h_sess)
            unload_fn()


class GpuDetector:
    """Detects installed GPUs (WMI with registry fallback) and ReBAR / SAM status."""

    def __init__(self, backend: SystemBackend) -> None:
        self.backend = backend

    def detect_gpus(self) -> list[GpuInfo]:
        gpus = self._detect_via_wmi()
        reg_map = self._scan_display_class_registry()
        if not gpus:
            gpus = list(reg_map.values())
        else:
            for g in gpus:
                for sub_key, reg_gpu in reg_map.items():
                    if reg_gpu.vendor == g.vendor and (
                        reg_gpu.name.lower() in g.name.lower() or g.name.lower() in reg_gpu.name.lower()
                    ):
                        g.registry_subkey = sub_key
                        if g.vram_mb <= 0:
                            g.vram_mb = reg_gpu.vram_mb
                        break
        return gpus

    def _detect_via_wmi(self) -> list[GpuInfo]:
        ps = (
            "Get-CimInstance Win32_VideoController -ErrorAction Stop | "
            "Select-Object Name, AdapterCompatibility, DriverVersion, PNPDeviceID, AdapterRAM | "
            "ConvertTo-Json -Compress"
        )
        res = self.backend.run_powershell(ps, timeout=15)
        if not res.ok or not res.stdout.strip():
            return []
        try:
            data = json.loads(res.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            gpus: list[GpuInfo] = []
            for row in data:
                name = str(row.get("Name") or "Display Adapter")
                compat = str(row.get("AdapterCompatibility") or "")
                pnp = str(row.get("PNPDeviceID") or "")
                vendor = _classify_vendor(f"{name} {compat} {pnp}")
                ram_bytes = int(row.get("AdapterRAM") or 0)
                gpus.append(
                    GpuInfo(
                        name=name,
                        vendor=vendor,
                        driver_version=str(row.get("DriverVersion") or "Unknown"),
                        pnp_device_id=pnp,
                        vram_mb=max(0, ram_bytes // (1024 * 1024)),
                    )
                )
            return gpus
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

    def _scan_display_class_registry(self) -> dict[str, GpuInfo]:
        found: dict[str, GpuInfo] = {}
        for sub in self.backend.reg_enum_subkeys("HKLM", DISPLAY_CLASS_KEY):
            if not re.fullmatch(r"\d{4}", sub):
                continue
            full_key = f"{DISPLAY_CLASS_KEY}\\{sub}"
            desc = self.backend.reg_read("HKLM", full_key, "DriverDesc").get("value")
            if not desc:
                continue
            prov = self.backend.reg_read("HKLM", full_key, "ProviderName").get("value") or ""
            ver = self.backend.reg_read("HKLM", full_key, "DriverVersion").get("value") or "Unknown"
            match_id = self.backend.reg_read("HKLM", full_key, "MatchingDeviceId").get("value") or ""
            qw_mem = self.backend.reg_read("HKLM", full_key, "HardwareInformation.qwMemorySize").get("value")
            vram_mb = 0
            if isinstance(qw_mem, int):
                vram_mb = qw_mem // (1024 * 1024)
            elif isinstance(qw_mem, (bytes, bytearray)) and len(qw_mem) >= 8:
                vram_mb = int.from_bytes(qw_mem[:8], "little") // (1024 * 1024)
            vendor = _classify_vendor(f"{desc} {prov} {match_id}")
            found[full_key] = GpuInfo(
                name=str(desc),
                vendor=vendor,
                driver_version=str(ver),
                pnp_device_id=str(match_id),
                vram_mb=vram_mb,
                registry_subkey=full_key,
            )
        return found

    def check_rebar_status(self, gpu: GpuInfo | None) -> RebarStatus:
        if gpu is None:
            return RebarStatus("Unknown", "No primary GPU detected.")

        # 1. Fast check via nvidia-smi for NVIDIA GPUs
        if gpu.vendor == "NVIDIA":
            smi = self.backend.run_command(["nvidia-smi", "-q"], timeout=10)
            if smi.ok and smi.stdout:
                m = re.search(r"BAR1 Memory Usage.*?Total\s*:\s*(\d+)\s*MiB", smi.stdout, re.DOTALL | re.IGNORECASE)
                if m:
                    bar1_mb = int(m.group(1))
                    if bar1_mb > 256:
                        return RebarStatus("Enabled", f"Active (BAR1 Aperture: {bar1_mb} MiB)")
                    return RebarStatus("Disabled", f"Inactive (BAR1 Aperture: {bar1_mb} MiB <= 256 MiB)")

        # 2. Generic WMI PCIe Memory Range check (> 256 MB BAR)
        if gpu.pnp_device_id:
            esc = gpu.pnp_device_id.replace("'", "''")
            ps = (
                f"$pnp = '{esc}'; "
                "$links = Get-CimInstance Win32_PNPAllocatedResource -ErrorAction Stop | "
                "Where-Object { $_.Dependent.DeviceID -eq $pnp }; "
                "$maxMb = 0; "
                "foreach ($l in $links) { "
                "  $ant = $l.Antecedent; "
                "  if ($ant.EndingAddress -and $ant.StartingAddress) { "
                "    $mb = ([double]$ant.EndingAddress - [double]$ant.StartingAddress + 1) / 1MB; "
                "    if ($mb -gt $maxMb) { $maxMb = $mb } "
                "  } "
                "}; "
                "[math]::Round($maxMb, 0)"
            )
            res = self.backend.run_powershell(ps, timeout=15)
            if res.ok and res.stdout.strip().isdigit():
                max_mb = int(res.stdout.strip())
                if max_mb > 256:
                    return RebarStatus("Enabled", f"Active (Large Memory Range: {max_mb} MB)")
                if max_mb > 0:
                    return RebarStatus("Disabled", f"Disabled (Max Memory Range: {max_mb} MB)")

        return RebarStatus(
            "Unknown",
            "Could not verify automatically (run outside sandbox or check NVIDIA Control Panel / AMD Adrenalin).",
        )


class GpuTweaksModule:
    """Registers NVIDIA & AMD GPU optimization tweaks and cache cleaners."""

    NV_TELEMETRY_TASKS = (
        "NvTmRep_CrashReport1",
        "NvTmRep_CrashReport2",
        "NvTmRep_CrashReport3",
        "NvTmRep_CrashReport4",
        "NvTmMon",
        "NvProfileUpdaterDaily",
        "NvProfileUpdaterOnLogon",
    )

    def __init__(
        self,
        backend: SystemBackend,
        backup: BackupManager,
        manager: TweakManager,
        nvapi: NvApiDrsClient | None = None,
    ) -> None:
        self.backend = backend
        self.backup = backup
        self.manager = manager
        self.detector = GpuDetector(backend)
        self.nvapi = nvapi or NvApiDrsClient()
        self._register_nvidia()
        self._register_amd()

    # ------------------------------------------------------------------
    # NVIDIA Helpers
    # ------------------------------------------------------------------
    def _nv_read_dword(
        self, setting_id: int, target_val: int, labels: dict[int, str] | None = None
    ) -> TweakState:
        if not self.nvapi.available():
            return TweakState(False, "NVIDIA Driver (nvapi64.dll) not detected")
        try:
            info = self.nvapi.get_dword_setting(setting_id)
        except Exception as exc:
            return TweakState(False, "DRS Read Unavailable", error=str(exc))
        if not info.get("exists"):
            return TweakState(False, "Driver Default", {"exists": False, "value": None})
        val = int(info["value"])
        label = (labels or {}).get(val, f"0x{val:X}")
        return TweakState(
            val == target_val,
            f"Active: {label}" if val == target_val else f"Current: {label}",
            info,
            selected_option=label if labels else None,
        )

    def _nv_apply_dword(
        self, tweak_id: str, setting_id: int, value: int, label: str
    ) -> OperationResult:
        if not self.nvapi.available():
            return OperationResult(False, "nvapi64.dll not available on this system.")
        try:
            if not self.backup.has_baseline(tweak_id):
                orig = self.nvapi.get_dword_setting(setting_id)
                self.backup.capture_baseline(tweak_id, orig)
            self.nvapi.set_dword_setting(setting_id, value)
            self.backup.mark_applied(tweak_id, True)
            return OperationResult(True, f"NVIDIA DRS updated: {label}.")
        except Exception as exc:
            return OperationResult(False, f"NVIDIA DRS update failed: {exc}")

    def _nv_revert_dword(self, tweak_id: str, setting_id: int) -> OperationResult:
        if not self.nvapi.available():
            return OperationResult(False, "nvapi64.dll not available.")
        base = self.backup.get_baseline(tweak_id)
        if not base:
            return OperationResult(False, "No backup recorded for this NVIDIA setting.")
        try:
            if base.get("exists") and base.get("value") is not None:
                restore_val = int(base["value"])
                self.nvapi.set_dword_setting(setting_id, restore_val)
                msg = f"Restored NVIDIA DRS setting to original value ({restore_val})."
            else:
                self.nvapi.restore_default_setting(setting_id)
                msg = "Restored NVIDIA DRS setting to driver default."
            self.backup.clear_entry(tweak_id)
            return OperationResult(True, msg)
        except Exception as exc:
            return OperationResult(False, f"Failed to restore NVIDIA setting: {exc}")

    # Specific NVIDIA readers/appliers
    def _read_nv_low_latency(self) -> TweakState:
        if not self.nvapi.available():
            return TweakState(False, "NVIDIA Driver (nvapi64.dll) not detected")
        try:
            pre_info = self.nvapi.get_dword_setting(NV_SETTING_LOW_LATENCY)
            ultra_info = self.nvapi.get_dword_setting(NV_SETTING_ULTRA_LOW_LATENCY)
        except Exception as exc:
            return TweakState(False, "DRS Read Unavailable", error=str(exc))
        pre_val = pre_info.get("value")
        ultra_val = ultra_info.get("value")
        if ultra_val == 1:
            return TweakState(
                True,
                "Current: Ultra",
                {"max_prerender": pre_info, "ultra": ultra_info},
                selected_option="Ultra",
            )
        if pre_val == 1:
            return TweakState(
                True,
                "Current: On",
                {"max_prerender": pre_info, "ultra": ultra_info},
                selected_option="On",
            )
        return TweakState(
            False,
            "Current: Off / Driver Default",
            {"max_prerender": pre_info, "ultra": ultra_info},
            selected_option="On",
        )

    def _apply_nv_low_latency(self, option: str = "On") -> OperationResult:
        if not self.nvapi.available():
            return OperationResult(False, "nvapi64.dll not available on this system.")
        try:
            if not self.backup.has_baseline("nvidia_low_latency"):
                orig_pre = self.nvapi.get_dword_setting(NV_SETTING_LOW_LATENCY)
                orig_ultra = self.nvapi.get_dword_setting(NV_SETTING_ULTRA_LOW_LATENCY)
                self.backup.capture_baseline(
                    "nvidia_low_latency",
                    {"max_prerender": orig_pre, "ultra": orig_ultra},
                )
            self.nvapi.set_dword_setting(NV_SETTING_LOW_LATENCY, 1)
            if option == "Ultra":
                self.nvapi.set_dword_setting(NV_SETTING_ULTRA_LOW_LATENCY, 1)
            else:
                self.nvapi.restore_default_setting(NV_SETTING_ULTRA_LOW_LATENCY)
            self.backup.mark_applied("nvidia_low_latency", True)
            return OperationResult(True, f"NVIDIA DRS updated: Low Latency Mode = {option}.")
        except Exception as exc:
            return OperationResult(False, f"NVIDIA DRS update failed: {exc}")

    def _revert_nv_low_latency(self) -> OperationResult:
        if not self.nvapi.available():
            return OperationResult(False, "nvapi64.dll not available.")
        base = self.backup.get_baseline("nvidia_low_latency")
        if not base:
            return OperationResult(False, "No backup recorded for NVIDIA Low Latency Mode.")
        try:
            for key, sid in (
                ("max_prerender", NV_SETTING_LOW_LATENCY),
                ("ultra", NV_SETTING_ULTRA_LOW_LATENCY),
            ):
                snap = base.get(key) or {}
                if snap.get("exists") and snap.get("value") is not None:
                    self.nvapi.set_dword_setting(sid, int(snap["value"]))
                else:
                    self.nvapi.restore_default_setting(sid)
            self.backup.clear_entry("nvidia_low_latency")
            return OperationResult(True, "Restored NVIDIA Low Latency Mode from backup.")
        except Exception as exc:
            return OperationResult(False, f"Failed to restore NVIDIA Low Latency Mode: {exc}")

    def _read_nv_shader_cache(self) -> TweakState:
        if not self.nvapi.available():
            return TweakState(False, "NVIDIA Driver (nvapi64.dll) not detected")
        try:
            info = self.nvapi.get_dword_setting(NV_SETTING_SHADER_CACHE)
        except Exception as exc:
            return TweakState(False, "DRS Read Unavailable", error=str(exc))
        val = info.get("value")
        if val == 0xFFFFFFFF:
            return TweakState(True, "Active: Unlimited", info, selected_option="Unlimited")
        if val == 0x00002800:
            return TweakState(True, "Active: 10 GB", info, selected_option="10 GB")
        return TweakState(False, f"Current: Driver Default ({val})", info, selected_option="10 GB")

    def _apply_nv_shader_cache(self, option: str = "10 GB") -> OperationResult:
        val = SHADER_CACHE_MODES.get(option, 0x00002800)
        if val is None:
            val = 0x00002800
        return self._nv_apply_dword("nvidia_shader_cache", NV_SETTING_SHADER_CACHE, val, f"Shader Cache Size = {option}")

    # NVIDIA Telemetry Tasks & Service
    def _read_nv_telemetry(self) -> TweakState:
        ps = (
            "$svc = Get-Service -Name 'NvTelemetryContainer' -ErrorAction SilentlyContinue; "
            "$tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'NvTm*' -or $_.TaskName -like 'NvProfileUpdater*' }; "
            "$disabledTasks = @($tasks | Where-Object { $_.State -eq 'Disabled' }).Count; "
            "$totalTasks = @($tasks).Count; "
            "[PSCustomObject]@{ SvcStart=($svc.StartType -as [string]); SvcStatus=($svc.Status -as [string]); Disabled=$disabledTasks; Total=$totalTasks } | ConvertTo-Json -Compress"
        )
        res = self.backend.run_powershell(ps, timeout=15)
        if not res.ok or not res.stdout.strip():
            return TweakState(False, "Not Detected / Unavailable")
        try:
            d = json.loads(res.stdout.strip())
            total = int(d.get("Total") or 0)
            disabled = int(d.get("Disabled") or 0)
            svc_start = str(d.get("SvcStart") or "")
            if total == 0 and not svc_start:
                return TweakState(False, "No NVIDIA Telemetry services/tasks installed")
            all_off = (svc_start in ("Disabled", "")) and (disabled == total)
            return TweakState(
                all_off,
                f"Disabled ({disabled}/{total} tasks, Svc={svc_start or 'N/A'})" if all_off else f"Active ({disabled}/{total} tasks disabled, Svc={svc_start or 'N/A'})",
                d,
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            return TweakState(False, "Status Unknown")

    def _apply_nv_telemetry(self) -> OperationResult:
        ps_cap = (
            "$svc = Get-CimInstance Win32_Service -Filter \"Name='NvTelemetryContainer'\" -ErrorAction SilentlyContinue; "
            "$tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'NvTm*' -or $_.TaskName -like 'NvProfileUpdater*' } | "
            "ForEach-Object { [PSCustomObject]@{ Name=$_.TaskName; Path=$_.TaskPath; State=([string]$_.State) } }; "
            "[PSCustomObject]@{ SvcStartMode=($svc.StartMode); Tasks=@($tasks) } | ConvertTo-Json -Compress -Depth 3"
        )
        cap_res = self.backend.run_powershell(ps_cap, timeout=15)
        if cap_res.ok and cap_res.stdout.strip():
            try:
                self.backup.capture_baseline("nvidia_disable_telemetry", json.loads(cap_res.stdout.strip()))
            except json.JSONDecodeError:
                self.backup.capture_baseline("nvidia_disable_telemetry", {})
        else:
            self.backup.capture_baseline("nvidia_disable_telemetry", {})

        ps_disable = (
            "Get-ScheduledTask -ErrorAction SilentlyContinue | "
            "Where-Object { $_.TaskName -like 'NvTm*' -or $_.TaskName -like 'NvProfileUpdater*' } | "
            "Disable-ScheduledTask -ErrorAction SilentlyContinue | Out-Null; "
            "if (Get-Service -Name 'NvTelemetryContainer' -ErrorAction SilentlyContinue) { "
            "  Stop-Service -Name 'NvTelemetryContainer' -Force -ErrorAction SilentlyContinue; "
            "  Set-Service -Name 'NvTelemetryContainer' -StartupType Disabled -ErrorAction SilentlyContinue "
            "}"
        )
        res = self.backend.run_powershell(ps_disable, timeout=20)
        self.backup.mark_applied("nvidia_disable_telemetry", True)
        return OperationResult(
            True if res.ok else False,
            "Disabled NVIDIA Telemetry scheduled tasks and NvTelemetryContainer service."
            if res.ok
            else res.combined_output,
        )

    def _revert_nv_telemetry(self) -> OperationResult:
        base = self.backup.get_baseline("nvidia_disable_telemetry") or {}
        mode_map = {"Auto": "Automatic", "Manual": "Manual", "Disabled": "Disabled"}
        svc_mode = mode_map.get(str(base.get("SvcStartMode") or "Manual"), "Manual")
        cmds = [
            "Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -like 'NvTm*' -or $_.TaskName -like 'NvProfileUpdater*' } | Enable-ScheduledTask -ErrorAction SilentlyContinue | Out-Null",
            f"if (Get-Service -Name 'NvTelemetryContainer' -ErrorAction SilentlyContinue) {{ Set-Service -Name 'NvTelemetryContainer' -StartupType {svc_mode} -ErrorAction SilentlyContinue }}",
        ]
        self.backend.run_powershell("; ".join(cmds), timeout=20)
        self.backup.clear_entry("nvidia_disable_telemetry")
        return OperationResult(True, "Restored NVIDIA Telemetry tasks and service startup type.")

    # ------------------------------------------------------------------
    # AMD Radeon Helpers (Registry-backed per display class subkey)
    # ------------------------------------------------------------------
    def _find_amd_subkey(self) -> str | None:
        reg_gpus = self.detector._scan_display_class_registry()
        for subkey, info in reg_gpus.items():
            if info.vendor == "AMD":
                return subkey
        return None

    def _amd_read_dword(self, value_name: str, target_val: int, sub_suffix: str = "") -> TweakState:
        amd_key = self._find_amd_subkey()
        if not amd_key:
            return TweakState(False, "AMD Radeon adapter not detected")
        full_key = f"{amd_key}\\{sub_suffix}" if sub_suffix else amd_key
        snap = self.backend.reg_read("HKLM", full_key, value_name)
        if not snap.get("exists"):
            return TweakState(False, "Driver Default (Unset)", {"key": full_key, "value": None})
        val = snap.get("value")
        enabled = val == target_val
        return TweakState(
            enabled,
            f"Enabled ({value_name}={val})" if enabled else f"Disabled / Default ({value_name}={val})",
            {"key": full_key, "value": val},
        )

    def _amd_apply_dword(
        self, tweak_id: str, value_name: str, new_val: int, label: str, reboot: bool = False
    ) -> OperationResult:
        amd_key = self._find_amd_subkey()
        if not amd_key:
            return OperationResult(False, "No AMD Radeon display adapter key found in Registry.")
        if not self.backup.has_baseline(tweak_id):
            snap = self.backend.reg_read("HKLM", amd_key, value_name)
            self.backup.capture_baseline(
                tweak_id,
                {"key": amd_key, "name": value_name, "snapshot": serialize_reg_snapshot(snap)},
            )
        self.backend.reg_write("HKLM", amd_key, value_name, new_val, REG_DWORD)
        self.backup.mark_applied(tweak_id, True)
        return OperationResult(True, label, requires_reboot=reboot)

    def _amd_revert_value(self, tweak_id: str) -> OperationResult:
        base = self.backup.get_baseline(tweak_id)
        if not base:
            return OperationResult(False, "No backup snapshot recorded for this AMD setting.")
        self.backend.reg_restore(
            "HKLM",
            base["key"],
            base["name"],
            deserialize_reg_snapshot(base["snapshot"]),
        )
        self.backup.clear_entry(tweak_id)
        return OperationResult(True, f"Restored AMD setting '{base['name']}' from backup.")

    def _read_amd_surface_opt(self) -> TweakState:
        amd_key = self._find_amd_subkey()
        if not amd_key:
            return TweakState(False, "AMD Radeon adapter not detected")
        umd_key = f"{amd_key}\\UMD"
        snap = self.backend.reg_read("HKLM", umd_key, "SurfaceFormatReplacements")
        if not snap.get("exists"):
            return TweakState(False, "Driver Default")
        val = snap.get("value")
        is_on = (val in (1, "1", b"1\x00", b"1"))
        return TweakState(is_on, "Enabled" if is_on else f"Disabled ({val!r})")

    def _apply_amd_surface_opt(self) -> OperationResult:
        amd_key = self._find_amd_subkey()
        if not amd_key:
            return OperationResult(False, "No AMD Radeon display adapter key found.")
        umd_key = f"{amd_key}\\UMD"
        snap = self.backend.reg_read("HKLM", umd_key, "SurfaceFormatReplacements")
        if not self.backup.has_baseline("amd_surface_format_opt"):
            self.backup.capture_baseline(
                "amd_surface_format_opt",
                {
                    "key": umd_key,
                    "name": "SurfaceFormatReplacements",
                    "snapshot": serialize_reg_snapshot(snap),
                },
            )
        orig_type = snap.get("type")
        if orig_type == REG_SZ:
            self.backend.reg_write("HKLM", umd_key, "SurfaceFormatReplacements", "1", REG_SZ)
        elif orig_type == REG_DWORD:
            self.backend.reg_write("HKLM", umd_key, "SurfaceFormatReplacements", 1, REG_DWORD)
        else:
            reg_bin = getattr(winreg, "REG_BINARY", 3) if winreg else 3
            self.backend.reg_write("HKLM", umd_key, "SurfaceFormatReplacements", b"1\x00", reg_bin)
        self.backup.mark_applied("amd_surface_format_opt", True)
        return OperationResult(True, "Enabled AMD Surface Format Optimization.")

    # ------------------------------------------------------------------
    # GPU Shader Cache Cleaners
    # ------------------------------------------------------------------
    @staticmethod
    def clear_nvidia_shader_cache() -> CleanupReport:
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        targets = [
            CleanupTarget(
                id="nv_cache",
                name="NVIDIA Shader Cache",
                description="DXCache, GLCache, NV_Cache",
                paths=[
                    local_app / "NVIDIA" / "DXCache",
                    local_app / "NVIDIA" / "GLCache",
                    local_app / "NVIDIA Corporation" / "NV_Cache",
                ],
            )
        ]
        return CleanupManager(targets).clean_targets(["nv_cache"])

    @staticmethod
    def clear_amd_shader_cache() -> CleanupReport:
        local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        targets = [
            CleanupTarget(
                id="amd_cache",
                name="AMD Shader Cache",
                description="DxCache, DxcCache, GLCache, VkCache, OglCache",
                paths=[
                    local_app / "AMD" / "DxCache",
                    local_app / "AMD" / "DxcCache",
                    local_app / "AMD" / "GLCache",
                    local_app / "AMD" / "VkCache",
                    local_app / "AMD" / "OglCache",
                ],
            )
        ]
        return CleanupManager(targets).clean_targets(["amd_cache"])

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def _register_nvidia(self) -> None:
        items = [
            TweakItem(
                id="nvidia_power_max",
                name="Power Management Mode: Prefer Maximum Performance",
                category="GPU",
                subcategory="NVIDIA Driver Settings",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                gpu_vendor="NVIDIA",
                description="Prevents GPU clocks from dropping during brief low-load frames in competitive shooters, stabilizing 1% lows.",
                what_it_does="Configures the NVIDIA global driver profile to hold higher boost clocks during 3D games instead of aggressively downclocking to save watts.",
                example="In low-graphics competitive settings (like Fortnite Performance Mode or Valorant), prevents the GPU from mistakenly dropping to idle clocks and causing sudden FPS dips.",
                technical_details=f"NVIDIA DRS Base Profile ID 0x{NV_SETTING_POWER_MGMT:08X} = 1 (Prefer Maximum Performance).",
                read_fn=lambda: self._nv_read_dword(
                    NV_SETTING_POWER_MGMT, 1, {0: "Adaptive", 1: "Prefer Maximum Performance", 5: "Normal / Optimal Power"}
                ),
                apply_fn=lambda: self._nv_apply_dword(
                    "nvidia_power_max", NV_SETTING_POWER_MGMT, 1, "Power Management = Prefer Maximum Performance"
                ),
                revert_fn=lambda: self._nv_revert_dword("nvidia_power_max", NV_SETTING_POWER_MGMT),
            ),
            TweakItem(
                id="nvidia_low_latency",
                name="NVIDIA Low Latency Mode",
                category="GPU",
                subcategory="NVIDIA Driver Settings",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                gpu_vendor="NVIDIA",
                options=["On", "Ultra"],
                default_option="On",
                description="Limits pre-rendered CPU frames to 1 ('On') or enables Ultra Low Latency ('Ultra') when NVIDIA Reflex is unavailable.",
                what_it_does="Limits how many frames the CPU can queue ahead of the GPU to 1 ('On') or submits frames just-in-time right before rendering ('Ultra').",
                example="Reduces click-to-display mouse delay in older DX11/DX12 titles that do not have built-in NVIDIA Reflex (if a game supports Reflex, Reflex automatically overrides this).",
                technical_details=f"NVIDIA DRS Base Profile IDs 0x{NV_SETTING_LOW_LATENCY:08X} (Max pre-rendered frames=1) & 0x{NV_SETTING_ULTRA_LOW_LATENCY:08X} (Ultra).",
                read_fn=self._read_nv_low_latency,
                apply_fn=self._apply_nv_low_latency,
                revert_fn=self._revert_nv_low_latency,
            ),
            TweakItem(
                id="nvidia_texture_high_perf",
                name="Texture Filtering – Quality: High Performance",
                category="GPU",
                subcategory="NVIDIA Driver Settings",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                gpu_vendor="NVIDIA",
                description="Uses fast trilinear/anisotropic texture filtering optimizations to boost FPS with virtually zero perceptual loss.",
                what_it_does="Allows the NVIDIA driver to use faster texture filtering shortcuts instead of max-precision filtering across all games.",
                example="Gives a small free FPS boost (+2–5%) on ground/wall textures in fast-paced shooters while looking nearly identical during gameplay.",
                technical_details=f"NVIDIA DRS Base Profile ID 0x{NV_SETTING_TEX_FILTER_QUAL:08X} = 0x14 (High Performance).",
                read_fn=lambda: self._nv_read_dword(
                    NV_SETTING_TEX_FILTER_QUAL, 0x14, {0: "Quality", 0x0A: "Performance", 0x14: "High Performance"}
                ),
                apply_fn=lambda: self._nv_apply_dword(
                    "nvidia_texture_high_perf", NV_SETTING_TEX_FILTER_QUAL, 0x14, "Texture Filtering = High Performance"
                ),
                revert_fn=lambda: self._nv_revert_dword("nvidia_texture_high_perf", NV_SETTING_TEX_FILTER_QUAL),
            ),
            TweakItem(
                id="nvidia_shader_cache",
                name="NVIDIA Shader Cache Size",
                category="GPU",
                subcategory="NVIDIA Driver Settings",
                risk="Safe",
                requires_admin=False,
                requires_reboot=False,
                gpu_vendor="NVIDIA",
                options=["10 GB", "Unlimited"],
                default_option="10 GB",
                description="Expands global shader cache beyond the default 4 GB limit so large titles (Warzone, Fortnite DX12, GTA) do not evict compiled shaders and stutter.",
                what_it_does="Increases the maximum disk space NVIDIA can use to store pre-compiled game shaders from the default (~4 GB) up to 10 GB or Unlimited.",
                example="If you switch between Fortnite DX12, Warzone, Apex, and GTA, old shaders stop getting wiped out—preventing annoying stutter every time you launch a different game.",
                technical_details=f"NVIDIA DRS Base Profile ID 0x{NV_SETTING_SHADER_CACHE:08X} -> 0x2800 (10 GB) or 0xFFFFFFFF (Unlimited).",
                read_fn=self._read_nv_shader_cache,
                apply_fn=self._apply_nv_shader_cache,
                revert_fn=lambda: self._nv_revert_dword("nvidia_shader_cache", NV_SETTING_SHADER_CACHE),
            ),
            TweakItem(
                id="nvidia_disable_telemetry",
                name="Disable NVIDIA Telemetry Tasks & Service",
                category="GPU",
                subcategory="NVIDIA Driver Settings",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                gpu_vendor="NVIDIA",
                description="Disables NVIDIA background telemetry scheduled tasks and NvTelemetryContainer service to eliminate random background CPU spikes.",
                what_it_does="Disables NVIDIA's background crash-report/telemetry scheduled tasks and telemetry container service without affecting your display driver or Control Panel.",
                example="Eliminates periodic background CPU wake-ups and disk/network uploads from NVIDIA telemetry while you are in a match.",
                technical_details="Disables NvTm* / NvProfileUpdater* scheduled tasks and sets NvTelemetryContainer startup type to Disabled.",
                read_fn=self._read_nv_telemetry,
                apply_fn=self._apply_nv_telemetry,
                revert_fn=self._revert_nv_telemetry,
            ),
        ]
        for item in items:
            self.manager.register(item)

    def _register_amd(self) -> None:
        items = [
            TweakItem(
                id="amd_anti_lag",
                name="Enable Radeon Anti-Lag",
                category="GPU",
                subcategory="AMD Radeon Settings",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                gpu_vendor="AMD",
                description="Synchronizes CPU frame submission with GPU readiness to cut input lag in GPU-bound competitive games.",
                what_it_does="Enables Radeon Anti-Lag in the AMD driver so the CPU paces frame submission closely behind the GPU instead of building up a laggy queue.",
                example="When your GPU is running near 99% usage in Apex or Warzone, mouse clicks and camera turns register noticeably faster on screen.",
                technical_details=r"Display Class Registry <AMD>\KMD_DeLagEnabled = 1 (REG_DWORD).",
                read_fn=lambda: self._amd_read_dword("KMD_DeLagEnabled", 1),
                apply_fn=lambda: self._amd_apply_dword("amd_anti_lag", "KMD_DeLagEnabled", 1, "Enabled Radeon Anti-Lag."),
                revert_fn=lambda: self._amd_revert_value("amd_anti_lag"),
            ),
            TweakItem(
                id="amd_radeon_boost",
                name="Enable Radeon Boost (Dynamic Resolution)",
                category="GPU",
                subcategory="AMD Radeon Settings",
                risk="Caution",
                requires_admin=True,
                requires_reboot=False,
                gpu_vendor="AMD",
                description="Dynamically lowers render resolution during fast mouse movement for higher FPS. CAUTION: Can slightly soften image sharpness during flicks in supported DX11/DX12 games.",
                what_it_does="Enables Radeon Boost so supported games briefly lower render resolution during rapid camera movement, then snap right back to full sharpness when you stop moving.",
                example="During a fast 180-degree flick turn in supported shooters, FPS stays higher and smoother, though fast-moving backgrounds may look slightly softer for a split second.",
                technical_details=r"Display Class Registry <AMD>\KMD_RadeonBoostEnabled = 1 (REG_DWORD).",
                read_fn=lambda: self._amd_read_dword("KMD_RadeonBoostEnabled", 1),
                apply_fn=lambda: self._amd_apply_dword("amd_radeon_boost", "KMD_RadeonBoostEnabled", 1, "Enabled Radeon Boost."),
                revert_fn=lambda: self._amd_revert_value("amd_radeon_boost"),
            ),
            TweakItem(
                id="amd_surface_format_opt",
                name="Enable Surface Format Optimization",
                category="GPU",
                subcategory="AMD Radeon Settings",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                gpu_vendor="AMD",
                description="Allows the AMD driver to convert older render target formats into faster hardware-native formats with zero noticeable quality loss.",
                what_it_does="Lets the AMD driver automatically convert older render-target surface formats into faster native formats supported by your Radeon hardware.",
                example="Saves VRAM bandwidth and adds a small, free FPS bump in older DX9/DX11 titles with virtually no visible difference.",
                technical_details=r"Display Class Registry <AMD>\UMD\SurfaceFormatReplacements = 1.",
                read_fn=self._read_amd_surface_opt,
                apply_fn=self._apply_amd_surface_opt,
                revert_fn=lambda: self._amd_revert_value("amd_surface_format_opt"),
            ),
            TweakItem(
                id="amd_disable_ulps",
                name="Disable ULPS (Ultra Low Power State)",
                category="GPU",
                subcategory="AMD Radeon Settings",
                risk="Safe",
                requires_admin=True,
                requires_reboot=True,
                gpu_vendor="AMD",
                description="Prevents AMD GPUs from entering aggressive deep sleep between loads, eliminating clock-ramp stutters and wake lag.",
                what_it_does="Disables AMD's Ultra Low Power State deep-sleep mode in the driver registry (takes effect after restarting Windows).",
                example="Stops multi-GPU or Radeon cards from stuttering or taking a moment to ramp clocks back up when launching a game or alt-tabbing back in.",
                technical_details=r"Display Class Registry <AMD>\EnableUlps = 0 (REG_DWORD, Reboot required).",
                read_fn=lambda: self._amd_read_dword("EnableUlps", 0),
                apply_fn=lambda: self._amd_apply_dword("amd_disable_ulps", "EnableUlps", 0, "Disabled AMD ULPS (Reboot required).", reboot=True),
                revert_fn=lambda: self._amd_revert_value("amd_disable_ulps"),
            ),
            TweakItem(
                id="amd_disable_chill",
                name="Disable Radeon Chill (Lock Boost Clocks)",
                category="GPU",
                subcategory="AMD Radeon Settings",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                gpu_vendor="AMD",
                description="Ensures Radeon Chill dynamic frame throttling is turned off so GPU clocks stay responsive during stationary/peeking moments.",
                what_it_does="Turns off Radeon Chill's automatic FPS throttling so the driver does not lower your framerate when your mouse is still.",
                example="While holding an angle with a sniper in Valorant or Apex without moving your mouse, your FPS stays locked high instead of dropping down and lagging when an enemy peeks.",
                technical_details=r"Display Class Registry <AMD>\KMD_ChillEnabled = 0 (REG_DWORD).",
                read_fn=lambda: self._amd_read_dword("KMD_ChillEnabled", 0),
                apply_fn=lambda: self._amd_apply_dword("amd_disable_chill", "KMD_ChillEnabled", 0, "Disabled Radeon Chill."),
                revert_fn=lambda: self._amd_revert_value("amd_disable_chill"),
            ),
        ]
        for item in items:
            self.manager.register(item)
