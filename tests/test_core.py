"""Isolated unit tests for BackupManager, SystemBackend, SystemTweaks, Cleanup, Network, GPU, and GameBooster."""

from __future__ import annotations

import ctypes
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.backup_manager import BackupManager
from core.bios_module import (
    BIOS_REG_KEY,
    SECURE_BOOT_KEY,
    SUPPORTED_BRANDS,
    BiosInspector,
    classify_board_brand,
    evaluate_ram_xmp_warning,
)
from core.cleanup_manager import CleanupManager, CleanupTarget
from core.game_booster import CustomGameEntry, GameBooster, GameProfileManager
from core.gpu_module import (
    NVDRS_SETTING_V1,
    GpuDetector,
    GpuInfo,
    GpuTweaksModule,
    pick_primary_gpu,
)
from core.network_tweaks import NetworkAdapter, NetworkManager
from core.system_backend import (
    CommandResult,
    SystemBackend,
    deserialize_reg_snapshot,
    serialize_reg_snapshot,
)
from core.system_tweaks import SystemTweaks
from core.tweak_registry import TweakManager


class FakeRegistryBackend(SystemBackend):
    """In-memory mock of SystemBackend so tests never touch the host OS registry/powercfg."""

    def __init__(self, admin: bool = True) -> None:
        super().__init__()
        self._admin = admin
        self.reg: dict[tuple[str, str, str], tuple[object, int]] = {}
        self.commands: list[list[str] | str] = []
        self.ps_scripts: list[str] = []
        self.active_power_guid = "381b4222-f694-41f0-9685-ff5bb260df2e"
        self.power_schemes = [
            "381b4222-f694-41f0-9685-ff5bb260df2e (Balanced)",
            "e9a42b02-d5df-448d-aa00-03f14749eb61 (Ultimate Performance)",
        ]
        self.core_parking_ac = 10
        self.usb_suspend_ac = 1
        self.pcie_aspm_ac = 1

    def is_admin(self) -> bool:
        return self._admin

    def reg_read(self, hive, subkey, name):
        key = (str(hive).upper(), subkey, name)
        if key not in self.reg:
            return {"exists": False, "value": None, "type": None}
        val, rtype = self.reg[key]
        return {"exists": True, "value": val, "type": rtype}

    def reg_write(self, hive, subkey, name, value, reg_type):
        self.reg[(str(hive).upper(), subkey, name)] = (value, reg_type)

    def reg_delete_value(self, hive, subkey, name):
        self.reg.pop((str(hive).upper(), subkey, name), None)
        return True

    def reg_enum_values(self, hive, subkey):
        h = str(hive).upper()
        return [(n, v, t) for (kh, ks, n), (v, t) in self.reg.items() if kh == h and ks == subkey]

    def reg_enum_subkeys(self, hive, subkey):
        h = str(hive).upper()
        prefix = subkey + "\\"
        subs = set()
        for kh, ks, _ in self.reg:
            if kh == h and ks.startswith(prefix):
                rest = ks[len(prefix):]
                subs.add(rest.split("\\", 1)[0])
        return sorted(subs)

    def run_command(self, args, timeout=30):
        self.commands.append(args)
        if isinstance(args, list) and args[0] == "powercfg":
            if "/getactivescheme" in args:
                return CommandResult(0, f"Power Scheme GUID: {self.active_power_guid}  (Balanced)", "")
            if "/list" in args:
                return CommandResult(0, "\n".join(self.power_schemes), "")
            if "/setactive" in args:
                g = args[-1]
                if g != "SCHEME_CURRENT":
                    self.active_power_guid = g
                return CommandResult(0, "", "")
            if "/query" in args:
                if "0cc5b647-c1df-4637-891a-dec35c318583" in args:
                    return CommandResult(0, f"Current AC Power Setting Index: 0x{self.core_parking_ac:08x}", "")
                if "48e6b7a6-50f5-4782-a5d4-53bb8f07e226" in args:
                    return CommandResult(0, f"Current AC Power Setting Index: 0x{self.usb_suspend_ac:08x}", "")
                if "ee12f906-d277-404b-b6da-e5fa1a576df5" in args:
                    return CommandResult(0, f"Current AC Power Setting Index: 0x{self.pcie_aspm_ac:08x}", "")
            if "/setacvalueindex" in args:
                val = int(args[-1])
                if "0cc5b647-c1df-4637-891a-dec35c318583" in args:
                    self.core_parking_ac = val
                elif "48e6b7a6-50f5-4782-a5d4-53bb8f07e226" in args:
                    self.usb_suspend_ac = val
                elif "ee12f906-d277-404b-b6da-e5fa1a576df5" in args:
                    self.pcie_aspm_ac = val
                return CommandResult(0, "", "")
        return CommandResult(0, "OK", "")

    def run_powershell(self, script, timeout=30):
        self.ps_scripts.append(script)
        return CommandResult(0, "", "")


class TestBackupAndRegistry(unittest.TestCase):
    def test_first_touch_baseline_and_atomic_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bpath = Path(td) / "original_state.json"
            bm = BackupManager(bpath)
            self.assertTrue(bm.capture_baseline("t1", {"val": 2}))
            # Second capture must NOT overwrite genuine baseline
            self.assertFalse(bm.capture_baseline("t1", {"val": 38}))
            bm.mark_applied("t1", True)
            bm.record_restore_point("Pre-Tweak")

            reloaded = BackupManager(bpath)
            self.assertEqual(reloaded.get_baseline("t1"), {"val": 2})
            self.assertTrue(reloaded.is_applied("t1"))
            self.assertEqual(reloaded.get_last_restore_point()["description"], "Pre-Tweak")
            reloaded.clear_entry("t1")
            self.assertEqual(reloaded.list_modified_ids(), [])

    def test_binary_reg_snapshot_roundtrip(self) -> None:
        snap = {"exists": True, "value": b"\x31\x00\x02", "type": 3}
        ser = serialize_reg_snapshot(snap)
        self.assertEqual(ser["encoding"], "base64")
        deser = deserialize_reg_snapshot(ser)
        self.assertEqual(deser, snap)

        backend = FakeRegistryBackend()
        backend.reg_restore("HKLM", r"Software\Test", "MissingVal", {"exists": False, "value": None, "type": None})
        self.assertFalse(backend.reg_read("HKLM", r"Software\Test", "MissingVal")["exists"])


class TestSystemAndNetworkTweaks(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.backend = FakeRegistryBackend(admin=True)
        self.backup = BackupManager(self.base / "backup.json")
        self.manager = TweakManager(self.backend, self.backup)
        self.sys_tweaks = SystemTweaks(self.backend, self.backup, self.manager)
        self.net_mgr = NetworkManager(self.backend, self.backup, self.manager)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_system_tweaks_apply_and_undo_all(self) -> None:
        # Seed original Win32PrioritySeparation = 0x02
        self.backend.reg_write(
            "HKLM", r"SYSTEM\CurrentControlSet\Control\PriorityControl", "Win32PrioritySeparation", 2, 4
        )
        fake_adapter = NetworkAdapter(
            name="Ethernet",
            description="Intel I225-V",
            guid="{11111111-2222-3333-4444-555555555555}",
            link_speed="2.5 Gbps",
            mac="AA-BB-CC",
            hardware=True,
        )
        # Apply all Safe tweaks with mocked active adapter
        with patch.object(self.net_mgr, "get_active_adapters", return_value=[fake_adapter]):
            results = self.manager.apply_all_safe()
        self.assertTrue(all(r.ok for _, r in results))

        # Caution tweaks (VBS, HAGS) must NOT be applied by apply_all_safe
        self.assertFalse(self.manager.refresh_tweak("disable_core_isolation_vbs").enabled)
        self.assertFalse(self.manager.refresh_tweak("hags_toggle").enabled)

        # Verify Safe tweaks actually applied
        self.assertTrue(self.manager.refresh_tweak("win32_priority_separation").enabled)
        self.assertTrue(self.manager.refresh_tweak("windows_game_mode").enabled)
        self.assertTrue(self.manager.refresh_tweak("disable_core_parking").enabled)
        self.assertEqual(self.backend.core_parking_ac, 100)
        self.assertEqual(self.backend.active_power_guid, "e9a42b02-d5df-448d-aa00-03f14749eb61")

        # Undo All restores exact original values
        undo_res = self.manager.undo_all()
        self.assertTrue(all(r.ok for _, r in undo_res))
        self.assertEqual(
            self.backend.reg_read(
                "HKLM", r"SYSTEM\CurrentControlSet\Control\PriorityControl", "Win32PrioritySeparation"
            )["value"],
            2,
        )
        self.assertEqual(self.backend.core_parking_ac, 10)
        self.assertEqual(self.backend.active_power_guid, "381b4222-f694-41f0-9685-ff5bb260df2e")

    def test_nagle_per_guid_apply_and_revert(self) -> None:
        fake_adapter = NetworkAdapter(
            name="Ethernet",
            description="Intel I225-V",
            guid="{11111111-2222-3333-4444-555555555555}",
            link_speed="2.5 Gbps",
            mac="AA-BB-CC",
        )
        with patch.object(self.net_mgr, "get_active_adapters", return_value=[fake_adapter]):
            res = self.manager.apply_tweak("disable_nagle")
            self.assertTrue(res.ok)
            self.assertTrue(self.manager.refresh_tweak("disable_nagle").enabled)

            rev = self.manager.revert_tweak("disable_nagle")
            self.assertTrue(rev.ok)
            self.assertFalse(self.manager.refresh_tweak("disable_nagle").enabled)


class TestGpuAndCleanupAndBooster(unittest.TestCase):
    def test_nvdrs_struct_size_and_gpu_priority(self) -> None:
        # Official NVAPI NVDRS_SETTING_V1 size on 64-bit Windows is 12,320 bytes
        self.assertEqual(ctypes.sizeof(NVDRS_SETTING_V1), 12320)

        gpus = [
            GpuInfo("Intel UHD Graphics 770", "Intel", "31.0", "PCI\\VEN_8086", vram_mb=128),
            GpuInfo("NVIDIA GeForce RTX 4080", "NVIDIA", "566.14", "PCI\\VEN_10DE", vram_mb=16384),
        ]
        primary = pick_primary_gpu(gpus)
        self.assertIsNotNone(primary)
        self.assertEqual(primary.vendor, "NVIDIA")

    def test_amd_registry_tweaks_apply_and_revert(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            backend = FakeRegistryBackend(admin=True)
            amd_sub = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0000"
            backend.reg_write("HKLM", amd_sub, "DriverDesc", "AMD Radeon RX 7900 XTX", 1)
            backend.reg_write("HKLM", amd_sub, "EnableUlps", 1, 4)

            backup = BackupManager(Path(td) / "b.json")
            mgr = TweakManager(backend, backup)
            GpuTweaksModule(backend, backup, mgr)

            self.assertTrue(mgr.apply_tweak("amd_anti_lag").ok)
            self.assertTrue(mgr.apply_tweak("amd_disable_ulps").ok)
            self.assertEqual(backend.reg_read("HKLM", amd_sub, "KMD_DeLagEnabled")["value"], 1)
            self.assertEqual(backend.reg_read("HKLM", amd_sub, "EnableUlps")["value"], 0)

            mgr.undo_all()
            self.assertFalse(backend.reg_read("HKLM", amd_sub, "KMD_DeLagEnabled")["exists"])
            self.assertEqual(backend.reg_read("HKLM", amd_sub, "EnableUlps")["value"], 1)

    def test_cleanup_manager_isolated_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = Path(td) / "D3DSCache"
            cache_dir.mkdir()
            (cache_dir / "shader1.bin").write_bytes(b"A" * 2048)
            sub = cache_dir / "nested"
            sub.mkdir()
            (sub / "shader2.bin").write_bytes(b"B" * 1024)

            cm = CleanupManager(
                [CleanupTarget("dx", "DX", "desc", [cache_dir])]
            )
            scan = cm.scan_targets()
            self.assertEqual(scan["dx"].files, 2)
            self.assertEqual(scan["dx"].bytes_total, 3072)

            rep = cm.clean_targets(["dx"])
            self.assertEqual(rep.files_deleted, 2)
            self.assertEqual(rep.bytes_freed, 3072)

    def test_fortnite_ini_and_custom_game_and_whitelist(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data_dir = base / "data"
            bak_dir = base / "backups"
            ini_path = base / "GameUserSettings.ini"
            ini_path.write_text(
                "[/Script/FortniteGame.FortGameUserSettings]\n"
                "ResolutionSizeX=1920\nResolutionSizeY=1080\nFullscreenMode=1\n",
                encoding="utf-8",
            )

            backend = FakeRegistryBackend(admin=True)
            backup = BackupManager(bak_dir / "original_state.json")
            mgr = TweakManager(backend, backup)
            pm = GameProfileManager(backend, backup, mgr, data_dir, bak_dir)

            res = pm.apply_fortnite_resolution(1720, 1080, ini_path=ini_path)
            self.assertTrue(res.ok)
            self.assertEqual(pm.read_fortnite_resolution(ini_path), (1720, 1080))
            self.assertTrue(pm.restore_fortnite_ini(ini_path).ok)
            self.assertEqual(pm.read_fortnite_resolution(ini_path), (1920, 1080))

            # Custom .exe priority apply + revert
            entry = CustomGameEntry("Valorant", "VALORANT-Win64-Shipping.exe", r"C:\Riot\VALORANT.exe", True, True)
            self.assertTrue(pm.add_or_update_custom_game(entry).ok)
            self.assertEqual(
                backend.reg_read(
                    "HKLM",
                    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\VALORANT-Win64-Shipping.exe\PerfOptions",
                    "CpuPriorityClass",
                )["value"],
                3,
            )
            self.assertTrue(pm.remove_custom_game("VALORANT-Win64-Shipping.exe").ok)
            self.assertFalse(
                backend.reg_read(
                    "HKLM",
                    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\VALORANT-Win64-Shipping.exe\PerfOptions",
                    "CpuPriorityClass",
                )["exists"]
            )

            # GameBooster whitelist test
            booster = GameBooster(data_dir, bak_dir)
            wl_proc = MagicMock()
            wl_proc.pid = 100
            wl_proc.info = {"pid": 100, "name": "epicgameslauncher.exe", "exe": "", "cmdline": [], "cwd": ""}
            bloat_proc = MagicMock()
            bloat_proc.pid = 200
            bloat_proc.info = {"pid": 200, "name": "chrome.exe", "exe": "", "cmdline": [], "cwd": ""}

            with patch("core.game_booster.psutil.process_iter", return_value=[wl_proc, bloat_proc]):
                bres = booster.boost_now(
                    target_exes=["epicgameslauncher.exe", "chrome.exe"],
                    whitelist_launchers=["Epic Games"],
                    mode="suspend",
                )
            wl_proc.suspend.assert_not_called()
            bloat_proc.suspend.assert_called_once()
            self.assertIn("epicgameslauncher.exe", bres.skipped_whitelisted)

    def test_all_tweaks_have_plain_english_details_and_examples(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            backend = FakeRegistryBackend(admin=True)
            backup = BackupManager(Path(td) / "b.json")
            mgr = TweakManager(backend, backup)
            SystemTweaks(backend, backup, mgr)
            NetworkManager(backend, backup, mgr)
            GpuTweaksModule(backend, backup, mgr)

            tweaks = mgr.all_tweaks()
            self.assertGreaterEqual(len(tweaks), 23)
            for item in tweaks:
                self.assertTrue(item.what_it_does.strip(), f"{item.id} missing what_it_does")
                self.assertTrue(item.example.strip(), f"{item.id} missing example")
                self.assertTrue(item.technical_details.strip(), f"{item.id} missing technical_details")

    def test_bios_module_detection_xmp_warning_and_guides(self) -> None:
        self.assertEqual(classify_board_brand("ASRock", "B550M Phantom Gaming 4")[0], "ASRock")
        self.assertEqual(classify_board_brand("ASUSTeK COMPUTER INC.", "ROG STRIX")[0], "ASUS")
        self.assertEqual(classify_board_brand("Micro-Star International Co., Ltd.", "MAG")[0], "MSI")
        self.assertEqual(classify_board_brand("Gigabyte Technology Co., Ltd.", "AORUS")[0], "Gigabyte")
        self.assertEqual(classify_board_brand("Unknown Vendor")[0], "Generic")

        # XMP warning thresholds for DDR4 & DDR5
        self.assertTrue(evaluate_ram_xmp_warning(2133, 26))
        self.assertTrue(evaluate_ram_xmp_warning(2400, 26))
        self.assertFalse(evaluate_ram_xmp_warning(3200, 26))
        self.assertTrue(evaluate_ram_xmp_warning(4800, 34))
        self.assertFalse(evaluate_ram_xmp_warning(6000, 34))

        with tempfile.TemporaryDirectory() as td:
            backend = FakeRegistryBackend(admin=True)
            backend.reg_write("HKLM", BIOS_REG_KEY, "BaseBoardManufacturer", "ASRock", 1)
            backend.reg_write("HKLM", BIOS_REG_KEY, "BaseBoardProduct", "B550M Phantom Gaming 4", 1)
            backend.reg_write("HKLM", BIOS_REG_KEY, "BIOSVersion", "P4.00", 1)
            backend.reg_write("HKLM", SECURE_BOOT_KEY, "UEFISecureBootEnabled", 1, 4)

            insp = BiosInspector(backend, Path(td))
            info = insp.detect_bios_info()
            self.assertEqual(info.detected_brand, "ASRock")
            self.assertEqual(info.bios_version, "P4.00")
            self.assertEqual(info.secure_boot, "Enabled")

            # Checklist persistence
            insp.set_checked("bios_xmp_expo", True)
            self.assertTrue(insp.load_checklist().get("bios_xmp_expo"))

            # All BIOS guides have complete fields & all 5 brand paths
            guides = insp.get_bios_guides()
            self.assertEqual(len(guides), 9)
            for g in guides:
                self.assertTrue(g.what_it_does.strip(), f"{g.id} missing what_it_does")
                self.assertTrue(g.example.strip(), f"{g.id} missing example")
                self.assertTrue(g.recommended_value.strip(), f"{g.id} missing recommended_value")
                for brand in SUPPORTED_BRANDS:
                    self.assertIn(brand, g.vendor_paths, f"{g.id} missing path for {brand}")
                    self.assertTrue(g.vendor_paths[brand].strip())


if __name__ == "__main__":
    unittest.main()
