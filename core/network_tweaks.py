"""Network & latency optimization module: NIC power saving, Nagle's Algorithm, and DNS."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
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
except ImportError:  # pragma: no cover
    REG_DWORD = 4


TCPIP_INTERFACES_KEY = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"

DNS_PRESETS: dict[str, tuple[str, list[str]]] = {
    "cloudflare": ("Cloudflare (1.1.1.1 / 1.0.0.1)", ["1.1.1.1", "1.0.0.1"]),
    "google": ("Google (8.8.8.8 / 8.8.4.4)", ["8.8.8.8", "8.8.4.4"]),
    "quad9": ("Quad9 (9.9.9.9 / 149.112.112.112)", ["9.9.9.9", "149.112.112.112"]),
}

POWER_SAVING_KEYWORDS = (
    "energy efficient ethernet",
    "energy-efficient ethernet",
    "eee",
    "green ethernet",
    "power saving",
    "ultra low power",
    "gigabit lite",
    "advanced eee",
    "idle power",
)


@dataclass(slots=True)
class NetworkAdapter:
    name: str
    description: str
    guid: str
    link_speed: str
    mac: str
    hardware: bool = True
    dns_servers: list[str] = field(default_factory=list)


class NetworkManager:
    """Manages active NIC power saving, Nagle's Algorithm (TCPNoDelay), and DNS presets."""

    DNS_BACKUP_KEY = "network_dns_original"

    def __init__(
        self,
        backend: SystemBackend,
        backup: BackupManager,
        manager: TweakManager,
    ) -> None:
        self.backend = backend
        self.backup = backup
        self.manager = manager
        self._register_all()

    def get_active_adapters(self) -> list[NetworkAdapter]:
        ps = (
            "$adapters = Get-NetAdapter -ErrorAction SilentlyContinue | "
            "Where-Object { $_.Status -eq 'Up' }; "
            "$out = @(); "
            "foreach ($a in $adapters) { "
            "  $dns = (Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue).ServerAddresses; "
            "  $out += [PSCustomObject]@{ "
            "    Name=$a.Name; Description=$a.InterfaceDescription; Guid=$a.InterfaceGuid; "
            "    LinkSpeed=$a.LinkSpeed; Mac=$a.MacAddress; Hardware=[bool]$a.HardwareInterface; "
            "    Dns=@($dns) "
            "  } "
            "}; "
            "$out | ConvertTo-Json -Compress -Depth 3"
        )
        res = self.backend.run_powershell(ps, timeout=20)
        adapters: list[NetworkAdapter] = []
        if res.ok and res.stdout.strip():
            try:
                parsed = json.loads(res.stdout.strip())
                if isinstance(parsed, dict):
                    parsed = [parsed]
                for row in parsed:
                    guid = str(row.get("Guid") or "").strip()
                    if guid and not guid.startswith("{"):
                        guid = "{" + guid + "}"
                    adapters.append(
                        NetworkAdapter(
                            name=str(row.get("Name") or "Adapter"),
                            description=str(row.get("Description") or ""),
                            guid=guid,
                            link_speed=str(row.get("LinkSpeed") or "Unknown"),
                            mac=str(row.get("Mac") or ""),
                            hardware=bool(row.get("Hardware", True)),
                            dns_servers=[str(d) for d in (row.get("Dns") or []) if d],
                        )
                    )
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

        if not adapters:
            adapters = self._fallback_adapters_from_registry()

        adapters.sort(key=lambda a: (not a.hardware, a.name.lower()))
        return adapters

    def _fallback_adapters_from_registry(self) -> list[NetworkAdapter]:
        """Registry fallback when NetAdapter PowerShell/CIM is restricted."""
        adapters: list[NetworkAdapter] = []
        for sub in self.backend.reg_enum_subkeys("HKLM", TCPIP_INTERFACES_KEY):
            if not sub.startswith("{"):
                continue
            full_key = f"{TCPIP_INTERFACES_KEY}\\{sub}"
            ip = self.backend.reg_read("HKLM", full_key, "DhcpIPAddress").get("value") or self.backend.reg_read("HKLM", full_key, "IPAddress").get("value")
            if not ip or ip in ("0.0.0.0", ["0.0.0.0"]):
                continue
            adapters.append(
                NetworkAdapter(
                    name=f"Interface {sub[:9]}...",
                    description="Active TCP/IP Interface (Registry Fallback)",
                    guid=sub,
                    link_speed="Unknown",
                    mac="",
                    hardware=True,
                    dns_servers=[],
                )
            )
        return adapters

    # ------------------------------------------------------------------
    # Nagle's Algorithm (TCPNoDelay + TcpAckFrequency per active GUID)
    # ------------------------------------------------------------------
    def _read_nagle(self) -> TweakState:
        adapters = [a for a in self.get_active_adapters() if a.guid]
        if not adapters:
            return TweakState(False, "No active interface GUID detected")

        disabled_count = 0
        for ad in adapters:
            key = f"{TCPIP_INTERFACES_KEY}\\{ad.guid}"
            no_delay = self.backend.reg_read("HKLM", key, "TCPNoDelay").get("value")
            ack_freq = self.backend.reg_read("HKLM", key, "TcpAckFrequency").get("value")
            if no_delay == 1 and ack_freq == 1:
                disabled_count += 1

        all_opt = disabled_count == len(adapters)
        txt = (
            f"Nagle Disabled on {disabled_count}/{len(adapters)} active interface(s)"
            if disabled_count
            else f"Default (Enabled on {len(adapters)} interface(s))"
        )
        return TweakState(all_opt, txt, {"count": len(adapters), "optimized": disabled_count})

    def _apply_nagle(self) -> OperationResult:
        adapters = [a for a in self.get_active_adapters() if a.guid]
        if not adapters:
            return OperationResult(False, "No active network adapter GUID found.")

        if not self.backup.has_baseline("disable_nagle"):
            snap_map: dict[str, Any] = {}
            for ad in adapters:
                key = f"{TCPIP_INTERFACES_KEY}\\{ad.guid}"
                snap_map[ad.guid] = {
                    "key": key,
                    "TCPNoDelay": serialize_reg_snapshot(
                        self.backend.reg_read("HKLM", key, "TCPNoDelay")
                    ),
                    "TcpAckFrequency": serialize_reg_snapshot(
                        self.backend.reg_read("HKLM", key, "TcpAckFrequency")
                    ),
                }
            self.backup.capture_baseline("disable_nagle", {"interfaces": snap_map})

        for ad in adapters:
            key = f"{TCPIP_INTERFACES_KEY}\\{ad.guid}"
            self.backend.reg_write("HKLM", key, "TCPNoDelay", 1, REG_DWORD)
            self.backend.reg_write("HKLM", key, "TcpAckFrequency", 1, REG_DWORD)

        self.backup.mark_applied("disable_nagle", True)
        return OperationResult(
            True,
            f"Disabled Nagle's Algorithm (TCPNoDelay=1, TcpAckFrequency=1) on {len(adapters)} interface(s).",
        )

    def _revert_nagle(self) -> OperationResult:
        base = self.backup.get_baseline("disable_nagle")
        if not base or "interfaces" not in base:
            return OperationResult(False, "No backup snapshot recorded for Nagle settings.")
        for info in base["interfaces"].values():
            key = info["key"]
            self.backend.reg_restore(
                "HKLM", key, "TCPNoDelay", deserialize_reg_snapshot(info["TCPNoDelay"])
            )
            self.backend.reg_restore(
                "HKLM",
                key,
                "TcpAckFrequency",
                deserialize_reg_snapshot(info["TcpAckFrequency"]),
            )
        self.backup.clear_entry("disable_nagle")
        return OperationResult(True, "Restored original TCPNoDelay / TcpAckFrequency values.")

    # ------------------------------------------------------------------
    # Disable Energy Efficient Ethernet / NIC Power Saving
    # ------------------------------------------------------------------
    def _query_nic_power_props(self) -> list[dict[str, Any]]:
        ps = (
            "$adapters = Get-NetAdapter -ErrorAction SilentlyContinue | "
            "Where-Object { $_.Status -eq 'Up' -and $_.HardwareInterface -eq $true }; "
            "$items = @(); "
            "foreach ($a in $adapters) { "
            "  $props = Get-NetAdapterAdvancedProperty -Name $a.Name -ErrorAction SilentlyContinue; "
            "  foreach ($p in $props) { "
            "    $items += [PSCustomObject]@{ "
            "      Adapter=$a.Name; DisplayName=$p.DisplayName; "
            "      RegistryKeyword=$p.RegistryKeyword; RegistryValue=[string]$p.RegistryValue "
            "    } "
            "  } "
            "}; "
            "$items | ConvertTo-Json -Compress"
        )
        res = self.backend.run_powershell(ps, timeout=20)
        if not res.ok or not res.stdout.strip():
            return []
        try:
            data = json.loads(res.stdout.strip())
            if isinstance(data, dict):
                data = [data]
            matched = []
            for row in data:
                dname = str(row.get("DisplayName") or "").lower()
                if any(kw in dname for kw in POWER_SAVING_KEYWORDS):
                    matched.append(row)
            return matched
        except (json.JSONDecodeError, TypeError):
            return []

    def _read_nic_power_saving(self) -> TweakState:
        props = self._query_nic_power_props()
        if not props:
            if self.backup.is_applied("disable_nic_power_saving"):
                return TweakState(True, "Applied (Power Saving Disabled)")
            return TweakState(False, "No EEE / Power-Saving properties exposed or CIM restricted")
        enabled_props = [p for p in props if str(p.get("RegistryValue", "0")) != "0"]
        if not enabled_props:
            return TweakState(True, f"Disabled across {len(props)} NIC power feature(s)")
        return TweakState(
            False,
            f"{len(enabled_props)}/{len(props)} NIC power-saving feature(s) currently active",
        )

    def _apply_nic_power_saving(self) -> OperationResult:
        props = self._query_nic_power_props()
        hw_adapters = [a.name for a in self.get_active_adapters() if a.hardware]
        if not props and not hw_adapters:
            return OperationResult(False, "No active hardware network adapter found.")

        self.backup.capture_baseline(
            "disable_nic_power_saving",
            {"properties": props, "adapters": hw_adapters},
        )

        cmds = []
        for p in props:
            ad_name = str(p["Adapter"]).replace("'", "''")
            kw = str(p["RegistryKeyword"]).replace("'", "''")
            cmds.append(
                f"Set-NetAdapterAdvancedProperty -Name '{ad_name}' -RegistryKeyword '{kw}' -RegistryValue 0 -ErrorAction SilentlyContinue"
            )
        for ad in hw_adapters:
            ad_esc = ad.replace("'", "''")
            cmds.append(
                f"Disable-NetAdapterPowerManagement -Name '{ad_esc}' -ErrorAction SilentlyContinue"
            )

        res = self.backend.run_powershell("; ".join(cmds), timeout=25)
        self.backup.mark_applied("disable_nic_power_saving", True)
        if not res.ok and not props:
            return OperationResult(False, res.combined_output or "Failed to update NIC power settings.")
        return OperationResult(
            True,
            f"Disabled NIC power saving / EEE on {len(hw_adapters)} adapter(s) ({len(props)} property(ies) tuned).",
        )

    def _revert_nic_power_saving(self) -> OperationResult:
        base = self.backup.get_baseline("disable_nic_power_saving")
        if not base:
            return OperationResult(False, "No backup snapshot recorded for NIC power saving.")
        cmds = []
        for p in base.get("properties", []):
            ad_name = str(p["Adapter"]).replace("'", "''")
            kw = str(p["RegistryKeyword"]).replace("'", "''")
            val = str(p["RegistryValue"]).replace("'", "''")
            cmds.append(
                f"Set-NetAdapterAdvancedProperty -Name '{ad_name}' -RegistryKeyword '{kw}' -RegistryValue '{val}' -ErrorAction SilentlyContinue"
            )
        for ad in base.get("adapters", []):
            ad_esc = ad.replace("'", "''")
            cmds.append(
                f"Enable-NetAdapterPowerManagement -Name '{ad_esc}' -ErrorAction SilentlyContinue"
            )
        if cmds:
            self.backend.run_powershell("; ".join(cmds), timeout=25)
        self.backup.clear_entry("disable_nic_power_saving")
        return OperationResult(True, "Restored original NIC EEE & power management properties.")

    # ------------------------------------------------------------------
    # DNS Flush & Low-Latency DNS Presets
    # ------------------------------------------------------------------
    def flush_dns(self) -> OperationResult:
        res = self.backend.run_command(["ipconfig", "/flushdns"])
        if res.ok:
            self.backend.log("INFO", "DNS", "Flushed Windows DNS resolver cache.")
            return OperationResult(True, "Flushed DNS resolver cache successfully.")
        return OperationResult(False, res.combined_output or "Failed to flush DNS.")

    def get_dns_state(self, adapter_name: str) -> list[str]:
        esc = adapter_name.replace("'", "''")
        ps = (
            f"(Get-DnsClientServerAddress -InterfaceAlias '{esc}' -AddressFamily IPv4 "
            "-ErrorAction SilentlyContinue).ServerAddresses | ConvertTo-Json -Compress"
        )
        res = self.backend.run_powershell(ps, timeout=15)
        if not res.ok or not res.stdout.strip():
            return []
        try:
            data = json.loads(res.stdout.strip())
            if isinstance(data, str):
                return [data]
            return [str(x) for x in data] if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def apply_dns_preset(self, adapter_name: str, preset_key: str) -> OperationResult:
        if not self.backend.is_admin():
            return OperationResult(False, "Changing DNS servers requires Administrator privileges.")
        if preset_key not in DNS_PRESETS:
            return OperationResult(False, f"Unknown DNS preset: {preset_key}")

        current = self.get_dns_state(adapter_name)
        saved = dict(self.backup.get_baseline(self.DNS_BACKUP_KEY) or {})
        if adapter_name not in saved:
            saved[adapter_name] = {"servers": current}
            self.backup.clear_entry(self.DNS_BACKUP_KEY)
            self.backup.capture_baseline(self.DNS_BACKUP_KEY, saved)
            self.backup.mark_applied(self.DNS_BACKUP_KEY, True)

        label, servers = DNS_PRESETS[preset_key]
        esc = adapter_name.replace("'", "''")
        addr_list = ",".join(f"'{s}'" for s in servers)
        ps = (
            f"Set-DnsClientServerAddress -InterfaceAlias '{esc}' -ServerAddresses @({addr_list}); "
            "ipconfig /flushdns | Out-Null"
        )
        res = self.backend.run_powershell(ps, timeout=20)
        if res.ok:
            self.backend.log("INFO", "DNS", f"Set {adapter_name} DNS to {label}")
            return OperationResult(True, f"Set '{adapter_name}' DNS to {label} and flushed cache.")
        return OperationResult(False, res.combined_output or "Failed to update DNS.")

    def restore_dns_adapter(self, adapter_name: str | None = None) -> OperationResult:
        saved = dict(self.backup.get_baseline(self.DNS_BACKUP_KEY) or {})
        if not saved:
            if adapter_name:
                if not self.backend.is_admin():
                    return OperationResult(False, "Resetting DNS to DHCP requires Admin.")
                esc = adapter_name.replace("'", "''")
                res = self.backend.run_powershell(
                    f"Set-DnsClientServerAddress -InterfaceAlias '{esc}' -ResetServerAddresses",
                    timeout=15,
                )
                return OperationResult(res.ok, "Reset DNS to automatic (DHCP)." if res.ok else res.combined_output)
            return OperationResult(True, "No custom DNS overrides recorded.")

        if not self.backend.is_admin():
            return OperationResult(False, "Restoring original DNS requires Administrator privileges.")

        targets = [adapter_name] if adapter_name and adapter_name in saved else list(saved.keys())
        for ad in targets:
            esc = ad.replace("'", "''")
            orig = saved[ad].get("servers") or []
            if orig:
                addr_list = ",".join(f"'{s}'" for s in orig)
                ps = f"Set-DnsClientServerAddress -InterfaceAlias '{esc}' -ServerAddresses @({addr_list})"
            else:
                ps = f"Set-DnsClientServerAddress -InterfaceAlias '{esc}' -ResetServerAddresses"
            self.backend.run_powershell(ps, timeout=15)
            del saved[ad]

        self.backup.clear_entry(self.DNS_BACKUP_KEY)
        if saved:
            self.backup.capture_baseline(self.DNS_BACKUP_KEY, saved)
            self.backup.mark_applied(self.DNS_BACKUP_KEY, True)
        self.flush_dns()
        return OperationResult(True, f"Restored original DNS configuration for {len(targets)} adapter(s).")

    def _register_all(self) -> None:
        self.manager.register(
            TweakItem(
                id="disable_nic_power_saving",
                name="Disable NIC Energy Efficient Ethernet & Power Saving",
                category="Network",
                subcategory="Adapter Power & Latency",
                risk="Caution",
                requires_admin=True,
                requires_reboot=False,
                description="Disables Energy Efficient Ethernet (EEE), Green Ethernet, and NIC sleep states so your Ethernet/Wi-Fi adapter never drops link speed or adds packet wake latency. WARNING: Can break or destabilize your Wi-Fi and/or Ethernet connection on some adapters.",
                what_it_does="Turns off Energy Efficient Ethernet (EEE), Green Ethernet, and network-card sleep modes on your active Ethernet/Wi-Fi adapter.",
                example="Stops your network card from briefly dropping into low-power mode during quiet moments, preventing sudden 20–100 ms ping spikes or packet bursts when combat starts.",
                warning="Enabling this tweak can break or destabilize your Wi-Fi and/or Ethernet connection (causing disconnects, packet loss, or slow Discord/game connections) on some network adapters.",
                technical_details="Disables EEE/Green Ethernet via Set-NetAdapterAdvancedProperty and Disable-NetAdapterPowerManagement on active hardware NICs.",
                read_fn=self._read_nic_power_saving,
                apply_fn=self._apply_nic_power_saving,
                revert_fn=self._revert_nic_power_saving,
            )
        )
        self.manager.register(
            TweakItem(
                id="disable_nagle",
                name="Disable Nagle's Algorithm (TCPNoDelay)",
                category="Network",
                subcategory="Adapter Power & Latency",
                risk="Safe",
                requires_admin=True,
                requires_reboot=False,
                description="Sends small TCP packets immediately without waiting to bundle them (TCPNoDelay=1, TcpAckFrequency=1), improving responsiveness in TCP-heavy lobbies & launchers.",
                what_it_does="Disables TCP packet batching (Nagle's Algorithm) on active network interfaces so Windows sends small TCP packets immediately instead of waiting to group them together.",
                example="Makes TCP-based games (such as MMOs like WoW/FFXIV, Minecraft servers, and in-game chat/lobby menus) respond more immediately instead of feeling slightly delayed.",
                technical_details=r"HKLM\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\<GUID> -> TCPNoDelay=1, TcpAckFrequency=1.",
                read_fn=self._read_nagle,
                apply_fn=self._apply_nagle,
                revert_fn=self._revert_nagle,
            )
        )
        self.manager.register_extra_undo("Original DNS", self.restore_dns_adapter)
