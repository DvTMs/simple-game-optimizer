# Simple Game Optimizer (Windows Game Optimizer)

A safe, transparent, and 100% reversible **Windows Game Optimizer** desktop application built with **Python 3.11 + PyQt6 + psutil**, designed to maximize FPS, stabilize 1% lows, and reduce system/input latency for competitive and heavy PC titles.

## Anti-Cheat & Safety Guarantees

- **Zero Game-File Injection:** Operates strictly at the Windows OS, power plan, network adapter, process priority, and official GPU driver configuration levels. Safe with **EAC, BattlEye, Riot Vanguard, and Ricochet**.
- **System Restore Point Prompt:** Automatically prompts to create a Windows System Restore Point before applying tweaks.
- **First-Touch JSON Baseline Backup:** Every modified registry value, power scheme GUID, service/task state, DNS configuration, and startup entry is captured once into `backups/original_state.json` before its first modification and never overwritten on repeat toggles.
- **Live State Inspection:** Every toggle reads back the real current Windows state rather than relying on cached UI flags.
- **One-Click Undo All:** Restores all backed-up original Windows settings, startup items, DNS presets, and custom game priority rules.
- **Risk Labels (`Safe` vs `Caution`):** `Apply Safe Tweaks` applies only `Safe`-labeled optimizations; `Caution` tweaks (such as disabling VBS/Core Isolation, HAGS, or Radeon Boost) must be toggled deliberately.

## Folder Structure

```text
windows-game-optimizer/
├── main.py                       # Application entry point & HiDPI setup
├── Launch Game Optimizer.bat     # Auto-elevated UAC launcher
├── requirements.txt              # PyQt6, psutil
├── README.md
├── core/
│   ├── backup_manager.py         # Atomic JSON baseline backup & restore tracking
│   ├── system_backend.py         # Admin check, PowerShell/CLI runner, Restore Point, winreg
│   ├── tweak_registry.py         # TweakItem, TweakState, OperationResult & TweakManager
│   ├── system_tweaks.py          # Power, CPU, Game Mode, VBS, Debloat & StartupManager
│   ├── cleanup_manager.py        # Temp, Prefetch, DX Shader Cache & Recycle Bin cleaner
│   ├── network_tweaks.py         # NIC EEE/Power Saving, Nagle TCPNoDelay, DNS presets
│   ├── gpu_module.py             # WMI/Registry GPU & ReBAR/SAM detection, NVIDIA DRS & AMD
│   ├── bios_module.py            # Firmware/UEFI inspection, brand-aware BIOS guides & UEFI reboot
│   ├── theme_manager.py          # 8 theme presets, customizer state, JSON persistence & import/export
│   └── game_booster.py           # Live process booster, Fortnite INI helper & Custom .exe
├── ui/
│   ├── theme.py                  # Dynamic QSS builder, live-retheming ToggleSwitch, Badge & TweakCard
│   ├── workers.py                # Non-blocking QThread workers
│   ├── dialogs.py                # Restore Point prompt, NVCleanstall guide, Custom Game, Logs
│   ├── main_window.py            # Main dashboard shell, top action bar & navigation
│   └── pages/
│       ├── dashboard_page.py     # Overview, GPU/ReBAR cards, quick actions
│       ├── system_page.py        # Power, Game Mode, Debloat, Startup & Cleanup
│       ├── network_page.py       # Active NIC, EEE, Nagle, DNS tools
│       ├── gpu_page.py           # Auto-detected NVIDIA / AMD optimization tabs
│       ├── games_page.py         # Live Game Booster & Game Profiles
│       ├── bios_page.py          # BIOS & Firmware diagnostics, guides & checklist
│       └── appearance_page.py    # Live theme presets, 11 color pickers, geometry & font customizer
├── data/
│   └── game_profiles.json        # Competitive presets for Fortnite, Apex Legends, GTA V/VI
├── backups/
│   └── .gitkeep                  # Runtime JSON backups & Fortnite INI backups
└── tests/
    └── test_core.py              # Isolated unit tests for all core modules
```

## Appearance & Live Theme Customizer

- **8 Built-in Presets** (defaults to **Crimson Forge**): `Crimson Forge`, `Emerald Pulse`, `Amethyst Neon`, `Solar Amber`, `Sakura Rose`, `Monochrome Stealth`, `Cyber Lime`, and `Arctic Cyan (Classic)`.
- **Full Live Customization:** Customize all 11 palette colors (`QColorDialog` or live hex edit), card/button corner radius, border width, accent tint intensity, UI density (`Compact` / `Comfortable` / `Spacious`), font family/size, and toggle switch style (`Pill` / `Rounded Square`) — with zero restart required.
- **Custom Presets & Portability:** Save/delete your own presets, reset to the base preset, or export/import theme JSON files. Settings persist locally in `data/theme_settings.json` (gitignored).

## Running the App

### Option 1 — Portable Download (No Python Required)
1. Go to the GitHub **[Releases](../../releases)** page and download **`SimpleGameOptimizer-v1.0.0-Windows-Portable.zip`**.
2. Extract the `.zip` folder anywhere on your PC.
3. Run **`SimpleGameOptimizer.exe`** (automatically prompts for Administrator UAC so all system, power, NIC, and Restore Point tweaks work).

### Option 2 — Run from Source
1. Double-click **`Launch Game Optimizer.bat`** (automatically creates `.venv` if needed and requests Administrator privileges via UAC).
2. Or run manually from an elevated terminal:
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```
