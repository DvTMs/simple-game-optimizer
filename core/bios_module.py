"""BIOS & Firmware inspection, brand-aware gaming BIOS guides, checklist, and UEFI reboot."""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from core.system_backend import SystemBackend
from core.tweak_registry import OperationResult


BIOS_REG_KEY = r"HARDWARE\DESCRIPTION\System\BIOS"
SECURE_BOOT_KEY = r"SYSTEM\CurrentControlSet\Control\SecureBoot\State"
PE_FW_KEY = r"SYSTEM\CurrentControlSet\Control\PEFirmwareType"

SUPPORTED_BRANDS = ("ASRock", "ASUS", "MSI", "Gigabyte", "Generic")


@dataclass(slots=True)
class BiosSystemInfo:
    board_manufacturer: str = "Unknown"
    board_product: str = "Unknown"
    bios_vendor: str = "Unknown"
    bios_version: str = "Unknown"
    bios_release_date: str = "Unknown"
    boot_mode: str = "Unknown"        # "UEFI" | "Legacy (CSM)" | "Unknown"
    secure_boot: str = "Unknown"      # "Enabled" | "Disabled" | "Unknown"
    ram_summary: str = "Unavailable (CIM restricted)"
    ram_mhz: int = 0
    ram_xmp_warning: bool = False
    tpm_status: str = "Unknown"
    virtualization_status: str = "Unknown"
    detected_brand: str = "Generic"
    bios_key_hint: str = "Del, F2, or F10"


@dataclass(slots=True)
class BiosSettingGuide:
    id: str
    name: str
    category: str
    risk: str  # "Safe" | "Caution"
    impact: str
    recommended_value: str
    summary: str
    what_it_does: str
    example: str
    vendor_paths: dict[str, str] = field(default_factory=dict)
    live_status_key: str | None = None


def classify_board_brand(manufacturer: str, product: str = "") -> tuple[str, str]:
    """Return canonical motherboard brand and standard BIOS entry hotkey hint."""
    low = f"{manufacturer} {product}".lower()
    if "asrock" in low:
        return "ASRock", "F2 or Del"
    if "asus" in low or "asustek" in low or "rog " in low or "tuf " in low:
        return "ASUS", "F2 or Del"
    if "msi" in low or "micro-star" in low:
        return "MSI", "Del"
    if "gigabyte" in low or "aorus" in low:
        return "Gigabyte", "Del"
    return "Generic", "Del, F2, or F10"


def evaluate_ram_xmp_warning(mhz: int, ddr_gen: int | None = None) -> bool:
    """Return True if RAM clock matches slow JEDEC base speed (XMP/DOCP/EXPO likely disabled)."""
    if mhz <= 0:
        return False
    # SMBIOSMemoryType: 26 = DDR4, 34 = DDR5
    if ddr_gen == 34 or (ddr_gen is None and mhz > 4000):
        return mhz <= 4800
    if ddr_gen == 26 or (ddr_gen is None and mhz <= 4000):
        return mhz <= 2400
    return False


class BiosInspector:
    """Reads live Windows firmware/BIOS metadata and provides brand-specific gaming guides."""

    def __init__(self, backend: SystemBackend, data_dir: str | Path) -> None:
        self.backend = backend
        self.data_dir = Path(data_dir)
        self.checklist_file = self.data_dir / "bios_checklist.json"

    def _detect_boot_mode(self) -> str:
        try:
            ft = ctypes.c_uint32(0)
            ok = ctypes.windll.kernel32.GetFirmwareType(ctypes.byref(ft))
            if ok:
                if ft.value == 2:
                    return "UEFI"
                if ft.value == 1:
                    return "Legacy (CSM)"
        except Exception:
            pass

        pe_fw = self.backend.reg_read("HKLM", PE_FW_KEY, "PEFirmwareType").get("value")
        if pe_fw == 2:
            return "UEFI"
        if pe_fw == 1:
            return "Legacy (CSM)"
        return "Unknown"

    def _detect_secure_boot(self) -> str:
        snap = self.backend.reg_read("HKLM", SECURE_BOOT_KEY, "UEFISecureBootEnabled")
        if not snap.get("exists"):
            return "Unknown"
        val = snap.get("value")
        if val == 1:
            return "Enabled"
        if val == 0:
            return "Disabled"
        return "Unknown"

    def _query_cim_hardware(self) -> tuple[str, int, bool, str, str]:
        """Best-effort CIM query for RAM speed, TPM 2.0, and CPU Virtualization."""
        ps = (
            "$ErrorActionPreference = 'SilentlyContinue'; "
            "$ram = @(Get-CimInstance Win32_PhysicalMemory | Select-Object ConfiguredClockSpeed, Speed, Capacity, SMBIOSMemoryType); "
            "$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1 VirtualizationFirmwareEnabled; "
            "$tpm = Get-Tpm; "
            "[PSCustomObject]@{ "
            "  Ram = $ram; "
            "  Virt = if ($null -ne $cpu) { $cpu.VirtualizationFirmwareEnabled } else { $null }; "
            "  TpmPresent = if ($null -ne $tpm) { $tpm.TpmPresent } else { $null }; "
            "  TpmReady = if ($null -ne $tpm) { $tpm.TpmReady } else { $null } "
            "} | ConvertTo-Json -Compress -Depth 3"
        )
        res = self.backend.run_powershell(ps, timeout=15)
        if not res.ok or not res.stdout.strip():
            return "Unavailable (CIM restricted)", 0, False, "Unknown", "Unknown"

        try:
            data = json.loads(res.stdout.strip())
        except (json.JSONDecodeError, TypeError):
            return "Unavailable (CIM restricted)", 0, False, "Unknown", "Unknown"

        ram_list = data.get("Ram") or []
        if isinstance(ram_list, dict):
            ram_list = [ram_list]

        ram_mhz = 0
        ddr_gen: int | None = None
        total_gb = 0.0
        for stick in ram_list:
            clk = int(stick.get("ConfiguredClockSpeed") or stick.get("Speed") or 0)
            if clk > ram_mhz:
                ram_mhz = clk
            smbios = stick.get("SMBIOSMemoryType")
            if isinstance(smbios, int) and smbios in (26, 34):
                ddr_gen = smbios
            cap = int(stick.get("Capacity") or 0)
            total_gb += cap / (1024**3)

        xmp_warn = evaluate_ram_xmp_warning(ram_mhz, ddr_gen)
        if ram_list and ram_mhz > 0:
            gen_txt = "DDR5" if ddr_gen == 34 else ("DDR4" if ddr_gen == 26 else "RAM")
            xmp_note = " (JEDEC base — check XMP/EXPO!)" if xmp_warn else " (XMP/EXPO active)"
            ram_summary = f"{int(round(total_gb))} GB {gen_txt} @ {ram_mhz} MT/s ({len(ram_list)} stick(s)){xmp_note}"
        elif ram_list:
            ram_summary = f"{int(round(total_gb))} GB across {len(ram_list)} stick(s)"
        else:
            ram_summary = "Unavailable (CIM restricted)"

        virt_raw = data.get("Virt")
        virt_status = (
            "Enabled" if virt_raw is True else ("Disabled" if virt_raw is False else "Unknown")
        )

        tpm_present = data.get("TpmPresent")
        tpm_ready = data.get("TpmReady")
        if tpm_present is True and tpm_ready is True:
            tpm_status = "Enabled & Ready"
        elif tpm_present is True:
            tpm_status = "Present (Not Ready)"
        elif tpm_present is False:
            tpm_status = "Disabled / Missing"
        else:
            tpm_status = "Unknown"

        return ram_summary, ram_mhz, xmp_warn, tpm_status, virt_status

    def detect_bios_info(self) -> BiosSystemInfo:
        mfg = str(self.backend.reg_read("HKLM", BIOS_REG_KEY, "BaseBoardManufacturer").get("value") or "Unknown")
        prod = str(self.backend.reg_read("HKLM", BIOS_REG_KEY, "BaseBoardProduct").get("value") or "Unknown")
        vendor = str(self.backend.reg_read("HKLM", BIOS_REG_KEY, "BIOSVendor").get("value") or "Unknown")
        ver = str(self.backend.reg_read("HKLM", BIOS_REG_KEY, "BIOSVersion").get("value") or "Unknown")
        date = str(self.backend.reg_read("HKLM", BIOS_REG_KEY, "BIOSReleaseDate").get("value") or "Unknown")

        boot_mode = self._detect_boot_mode()
        secure_boot = self._detect_secure_boot()
        brand, key_hint = classify_board_brand(mfg, prod)
        ram_summary, ram_mhz, xmp_warn, tpm_status, virt_status = self._query_cim_hardware()

        return BiosSystemInfo(
            board_manufacturer=mfg,
            board_product=prod,
            bios_vendor=vendor,
            bios_version=ver,
            bios_release_date=date,
            boot_mode=boot_mode,
            secure_boot=secure_boot,
            ram_summary=ram_summary,
            ram_mhz=ram_mhz,
            ram_xmp_warning=xmp_warn,
            tpm_status=tpm_status,
            virtualization_status=virt_status,
            detected_brand=brand,
            bios_key_hint=key_hint,
        )

    def reboot_to_uefi(self) -> OperationResult:
        if not self.backend.is_admin():
            return OperationResult(
                False,
                "Rebooting directly into UEFI firmware requires Administrator privileges.",
            )
        res = self.backend.run_command(["shutdown", "/r", "/fw", "/t", "3"])
        if res.ok:
            self.backend.log("INFO", "BIOS", "Scheduled reboot into UEFI firmware settings (3s).")
            return OperationResult(True, "Rebooting directly into UEFI / BIOS in 3 seconds...")
        return OperationResult(
            False,
            res.combined_output or "Could not schedule UEFI firmware reboot (system may be Legacy/CSM).",
        )

    def load_checklist(self) -> dict[str, bool]:
        if not self.checklist_file.exists():
            return {}
        try:
            raw = json.loads(self.checklist_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): bool(v) for k, v in raw.items()}
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def set_checked(self, setting_id: str, checked: bool) -> None:
        state = self.load_checklist()
        state[setting_id] = bool(checked)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.checklist_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self.checklist_file)

    @staticmethod
    def get_bios_guides() -> list[BiosSettingGuide]:
        return [
            BiosSettingGuide(
                id="bios_xmp_expo",
                name="XMP / DOCP / EXPO (RAM Speed Profile)",
                category="Memory & PCIe",
                risk="Safe",
                impact="High Impact",
                recommended_value="Enabled (Profile 1)",
                summary="Runs your memory at its rated advertised speed and timings instead of slow JEDEC fallback speeds.",
                what_it_does="Loads your RAM kit's factory-tested frequency and latency profile (XMP on Intel, DOCP/EXPO on AMD) instead of running at default 2133/2400 MT/s (DDR4) or 4800 MT/s (DDR5).",
                example="On a 3600 MT/s DDR4 or 6000 MT/s DDR5 kit, enabling XMP/EXPO can boost 1% low FPS by 10–25% in CPU-heavy games like Fortnite, Warzone, and Apex Legends.",
                vendor_paths={
                    "ASRock": "OC Tweaker -> DRAM Configuration -> Load XMP Setting / EXPO -> Profile 1",
                    "ASUS": "Ai Tweaker -> Ai Overclock Tuner -> XMP / DOCP / EXPO -> Profile 1",
                    "MSI": "OC -> DRAM Setting -> Extreme Memory Profile (XMP) / A-XMP / EXPO -> Enabled",
                    "Gigabyte": "Tweaker -> Extreme Memory Profile (X.M.P.) / EXPO -> Profile 1",
                    "Generic": "Overclocking / AI Tweaker / Memory Settings -> XMP / DOCP / EXPO -> Profile 1",
                },
                live_status_key="ram",
            ),
            BiosSettingGuide(
                id="bios_rebar_sam",
                name="Resizable BAR / Smart Access Memory (SAM)",
                category="Memory & PCIe",
                risk="Safe",
                impact="Medium Impact",
                recommended_value="Enabled (+ Above 4G Decoding)",
                summary="Allows the CPU to access your GPU's entire VRAM pool at once rather than in 256 MB windows (requires UEFI + CSM Disabled).",
                what_it_does="Enables Above 4G Decoding and Re-Size BAR Support on the PCIe bus so the CPU can map and stream textures/shaders across all of your graphics card's VRAM simultaneously.",
                example="Gives +3% to +12% FPS and smoother asset streaming in modern DX12/Vulkan titles (Warzone, GTA Enhanced, Cyberpunk) on RTX 30/40/50, RX 6000/7000, and Intel Arc GPUs.",
                vendor_paths={
                    "ASRock": "Advanced -> PCI Configuration -> Above 4G Decoding: Enabled -> Re-Size BAR Support: Enabled",
                    "ASUS": "Advanced -> PCI Subsystem Settings -> Above 4G Decoding: Enabled -> Re-Size BAR Support: Auto/On",
                    "MSI": "Settings -> Advanced -> PCIe/PCI Subsystem Settings -> Above 4G Memory: Enabled -> Re-Size BAR: Enabled",
                    "Gigabyte": "Settings -> IO Ports -> Above 4G Decoding: Enabled -> Re-Size BAR Support: Auto",
                    "Generic": "Advanced -> PCI / PCIe Subsystem -> Enable 'Above 4G Decoding' and 'Re-Size BAR Support'",
                },
                live_status_key="rebar",
            ),
            BiosSettingGuide(
                id="bios_pbo_limits",
                name="AMD PBO / Intel Power Limits (Sustained Boost)",
                category="CPU & Performance",
                risk="Caution",
                impact="Medium Impact",
                recommended_value="Enabled / Auto (Good Cooling)",
                summary="Allows your CPU to sustain higher multi-core boost clocks under load instead of throttling early to conservative motherboard power caps.",
                what_it_does="Raises or tunes CPU package power/current limits (Precision Boost Overdrive on AMD Ryzen; PL1/PL2 Turbo Power Limits on Intel) within your cooler's thermal headroom.",
                example="Keeps boost clocks locked higher during chaotic 120-player Warzone drops or dense GTA cities, reducing CPU-bound frame dips—watch CPU temps if using a stock cooler.",
                vendor_paths={
                    "ASRock": "Advanced -> AMD Overclocking -> Precision Boost Overdrive -> Enabled (or OC Tweaker -> Intel Power Limit)",
                    "ASUS": "Ai Tweaker -> Precision Boost Overdrive -> Enabled (or Internal CPU Power Management)",
                    "MSI": "OC -> Advanced CPU Configuration -> AMD Overclocking -> PBO -> Enabled (or CPU Cooler Tuning)",
                    "Gigabyte": "Tweaker / Settings -> AMD Overclocking -> Precision Boost Overdrive -> Enabled",
                    "Generic": "Overclocking / Advanced CPU -> Enable AMD PBO or set Intel PL1/PL2 limits to your cooler capacity",
                },
            ),
            BiosSettingGuide(
                id="bios_cstates",
                name="CPU Global C-States (Idle Sleep Depth)",
                category="CPU & Performance",
                risk="Caution",
                impact="1% Low Tuning",
                recommended_value="Auto/Enabled (X3D) or Test Disabled",
                summary="Controls whether CPU cores enter deep electrical sleep states when briefly idle; test carefully per CPU architecture.",
                what_it_does="Disabling Global C-States prevents cores from entering deep C6 sleep states between frame bursts, while leaving them Enabled allows AMD Ryzen X3D/Precision Boost to hit maximum single-core boost clocks.",
                example="On older Intel/non-X3D CPUs, disabling deep C-States can tighten input/frame consistency; on Ryzen 5000/7000/9000 (especially X3D), keep C-States Enabled so boost algorithms reach peak single-core speed.",
                vendor_paths={
                    "ASRock": "Advanced -> CPU Configuration -> Global C-state Control (or C-State Support)",
                    "ASUS": "Advanced -> AMD CBS / CPU Configuration -> Global C-state Control / CPU C-states",
                    "MSI": "OC -> Advanced CPU Configuration -> Global C-state Control / C-State",
                    "Gigabyte": "Settings -> AMD CBS / CPU Configuration -> Global C-state Control",
                    "Generic": "Advanced -> CPU Configuration -> Global C-state Control / CPU C-States",
                },
            ),
            BiosSettingGuide(
                id="bios_virtualization",
                name="CPU Virtualization (AMD SVM / Intel VT-x)",
                category="CPU & Performance",
                risk="Safe",
                impact="VM & Anti-Cheat",
                recommended_value="Enabled (if using VMs/Android emulators)",
                summary="Hardware CPU virtualization instruction support (separate from Windows Memory Integrity/VBS).",
                what_it_does="Exposes hardware virtualization instructions (SVM Mode on AMD, Intel Virtualization Technology / VT-x on Intel) to the OS—with zero FPS penalty unless Windows VBS/HVCI is active.",
                example="Required for WSL2, Docker, Android emulators, and certain tournament anti-cheats. You can safely leave SVM/VT-x Enabled in BIOS while toggling Windows VBS in the System tab.",
                vendor_paths={
                    "ASRock": "Advanced -> CPU Configuration -> SVM Mode (AMD) / Intel Virtualization Technology -> Enabled",
                    "ASUS": "Advanced -> CPU Configuration -> SVM Mode / Intel (VMX) Virtualization Technology -> Enabled",
                    "MSI": "OC -> CPU Features -> SVM Mode / Intel Virtualization Tech -> Enabled",
                    "Gigabyte": "Tweaker / Advanced CPU Settings -> SVM Mode / Intel Virtualization Technology -> Enabled",
                    "Generic": "Advanced -> CPU Configuration -> SVM Mode (AMD) or Intel VT-x / Virtualization -> Enabled",
                },
                live_status_key="virtualization",
            ),
            BiosSettingGuide(
                id="bios_secure_boot",
                name="Secure Boot (UEFI Verification)",
                category="Security & Anti-Cheat",
                risk="Safe",
                impact="Anti-Cheat Required",
                recommended_value="Enabled (Standard)",
                summary="Ensures only signed OS bootloaders load at startup—mandatory for Riot Vanguard (Valorant) on Windows 11 and several modern anti-cheats.",
                what_it_does="Enables UEFI Secure Boot signature checks before Windows boots, with zero runtime FPS impact once Windows is running.",
                example="Valorant (Vanguard) and FACEIT Anti-Cheat refuse to launch on Windows 11 with a VAN9003/Secure Boot error unless Secure Boot is Enabled in BIOS.",
                vendor_paths={
                    "ASRock": "Security -> Secure Boot -> Secure Boot: Enabled (Mode: Standard)",
                    "ASUS": "Boot -> Secure Boot -> OS Type: Windows UEFI mode",
                    "MSI": "Settings -> Security -> Secure Boot -> Secure Boot: Enabled",
                    "Gigabyte": "Boot -> Secure Boot -> Secure Boot: Enabled (Disable CSM first)",
                    "Generic": "Security / Boot -> Secure Boot -> Enabled (UEFI Mode)",
                },
                live_status_key="secure_boot",
            ),
            BiosSettingGuide(
                id="bios_tpm",
                name="TPM 2.0 (AMD fTPM / Intel PTT)",
                category="Security & Anti-Cheat",
                risk="Safe",
                impact="Anti-Cheat Required",
                recommended_value="Enabled (fTPM / PTT)",
                summary="Hardware Trusted Platform Module 2.0 required by Windows 11 and competitive anti-cheats like Riot Vanguard.",
                what_it_does="Activates your CPU's built-in firmware TPM 2.0 (AMD fTPM or Intel Platform Trust Technology) for cryptographic attestation.",
                example="Fixes 'TPM 2.0 must be enabled' errors in Valorant and Call of Duty / Warzone on Windows 11.",
                vendor_paths={
                    "ASRock": "Advanced -> CPU Configuration -> AMD fTPM Switch: AMD CPU fTPM (or Security -> Intel PTT: Enabled)",
                    "ASUS": "Advanced -> AMD fTPM Configuration -> Firmware TPM / PCH-FW Configuration -> PTT: Enabled",
                    "MSI": "Settings -> Security -> Trusted Computing -> Security Device Support: Enabled (AMD fTPM / Intel PTT)",
                    "Gigabyte": "Settings -> Miscellaneous -> AMD CPU fTPM: Enabled / Intel Platform Trust Technology: Enabled",
                    "Generic": "Security / Peripherals -> Trusted Computing -> Enable AMD fTPM or Intel PTT",
                },
                live_status_key="tpm",
            ),
            BiosSettingGuide(
                id="bios_csm",
                name="CSM (Compatibility Support Module)",
                category="Boot & Cooling",
                risk="Caution",
                impact="Required for ReBAR",
                recommended_value="Disabled (ONLY when Boot Mode is UEFI)",
                summary="Legacy BIOS compatibility layer that blocks Resizable BAR, SAM, and Secure Boot when left enabled.",
                what_it_does="Turns off legacy MBR/BIOS emulation so the motherboard boots natively in pure UEFI mode—unlocking Resizable BAR and Secure Boot.",
                example="If your Boot Mode banner above already says 'UEFI', disabling CSM lets you turn on ReBAR/SAM. CAUTION: If Boot Mode says 'Legacy (CSM)', do NOT disable CSM until you convert your OS drive to GPT (`mbr2gpt`), or Windows won't boot.",
                vendor_paths={
                    "ASRock": "Boot -> CSM (Compatibility Support Module) -> Launch CSM: Disabled",
                    "ASUS": "Boot -> CSM (Compatibility Support Module) -> Launch CSM: Disabled",
                    "MSI": "Settings -> Advanced -> Windows OS Configuration -> BIOS UEFI/CSM Mode: UEFI",
                    "Gigabyte": "Boot -> CSM Support -> Disabled",
                    "Generic": "Boot -> CSM / Legacy Boot Support -> Disabled (UEFI Only)",
                },
                live_status_key="boot_mode",
            ),
            BiosSettingGuide(
                id="bios_fan_curves",
                name="CPU & Case Fan Curves (Thermal Headroom)",
                category="Boot & Cooling",
                risk="Safe",
                impact="Thermal Stability",
                recommended_value="Standard / Performance Curve",
                summary="Prevents CPU/VRM thermal throttling during long gaming sessions by ramping airflow earlier.",
                what_it_does="Adjusts PWM fan speed steps vs. CPU/motherboard temperature inside BIOS hardware monitoring so heat doesn't build up inside the case.",
                example="Stops your CPU from hitting 90–95°C and dropping boost clocks 20 minutes into a ranked session or Warzone match.",
                vendor_paths={
                    "ASRock": "H/W Monitor -> Fan Tuning / CPU_FAN1 -> Performance Mode or Custom Curve",
                    "ASUS": "Q-Fan Control (F6) -> CPU & Chassis Fans -> Turbo / Custom Curve",
                    "MSI": "Hardware Monitor -> Smart Fan Mode -> Adjust temperature-to-PWM curve",
                    "Gigabyte": "Smart Fan 6 (F6) -> Fan Speed Control -> Normal / Full Speed / Custom",
                    "Generic": "Hardware Monitor / Fan Control -> Set CPU & Case fans to PWM + Performance/Custom curve",
                },
            ),
        ]
