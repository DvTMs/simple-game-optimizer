"""Multi-theme preset definitions, color math utilities, and JSON persistence."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

VALID_DENSITIES: tuple[str, ...] = ("Compact", "Comfortable", "Spacious")
VALID_FONTS: tuple[str, ...] = (
    "Segoe UI",
    "Consolas",
    "Calibri",
    "Verdana",
    "Bahnschrift",
)
VALID_TOGGLE_STYLES: tuple[str, ...] = ("Pill", "Rounded Square")

COLOR_FIELDS: tuple[str, ...] = (
    "accent_primary",
    "accent_secondary",
    "bg_canvas",
    "bg_surface",
    "bg_card",
    "border_color",
    "text_primary",
    "text_muted",
    "safe_color",
    "caution_color",
    "danger_color",
)

DEFAULT_THEME_NAME = "Crimson Forge"


def is_valid_hex(value: str) -> bool:
    return isinstance(value, str) and bool(_HEX_RE.match(value.strip()))


def normalize_hex(value: Any, fallback: str) -> str:
    if not isinstance(value, str):
        return fallback.upper()
    s = value.strip()
    if s and not s.startswith("#"):
        s = "#" + s
    if len(s) == 4 and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        s = "#" + "".join(c * 2 for c in s[1:])
    if _HEX_RE.match(s):
        return s.upper()
    return fallback.upper()


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    c = normalize_hex(color, "#000000")
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    r = max(0, min(255, int(round(r))))
    g = max(0, min(255, int(round(g))))
    b = max(0, min(255, int(round(b))))
    return f"#{r:02X}{g:02X}{b:02X}"


def mix_hex(color_a: str, color_b: str, ratio_b: float) -> str:
    """Linearly interpolate between color_a and color_b (ratio_b in 0..1)."""
    t = max(0.0, min(1.0, float(ratio_b)))
    ra, ga, ba = hex_to_rgb(color_a)
    rb, gb, bb = hex_to_rgb(color_b)
    return rgb_to_hex(
        ra + (rb - ra) * t,
        ga + (gb - ga) * t,
        ba + (bb - ba) * t,
    )


def relative_luminance(color: str) -> float:
    r, g, b = hex_to_rgb(color)

    def _chan(v: int) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    return 0.2126 * _chan(r) + 0.7152 * _chan(g) + 0.0722 * _chan(b)


def contrast_text(bg_hex: str, light: str = "#FFFFFF", dark: str = "#0A0A0B") -> str:
    """Pick high-contrast foreground color (light or dark) against bg_hex."""
    lum = relative_luminance(bg_hex)
    return dark if lum > 0.45 else light


def _clamp_int(value: Any, low: int, high: int, fallback: int) -> int:
    try:
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, num))


@dataclass
class ThemeConfig:
    """Complete theme configuration covering colors, geometry, typography, and toggle style."""

    name: str
    accent_primary: str
    accent_secondary: str
    bg_canvas: str
    bg_surface: str
    bg_card: str
    border_color: str
    text_primary: str
    text_muted: str
    safe_color: str
    caution_color: str
    danger_color: str
    is_custom: bool = False
    card_radius: int = 10
    button_radius: int = 7
    border_width: int = 1
    accent_tint_pct: int = 18
    density: str = "Comfortable"
    font_family: str = "Segoe UI"
    font_size: int = 13
    toggle_style: str = "Pill"

    def sanitized(self, fallback: ThemeConfig | None = None) -> ThemeConfig:
        base = fallback or DEFAULT_THEME
        kwargs: dict[str, Any] = {
            "name": str(self.name).strip() or base.name,
            "is_custom": bool(self.is_custom),
            "card_radius": _clamp_int(self.card_radius, 0, 18, base.card_radius),
            "button_radius": _clamp_int(self.button_radius, 0, 14, base.button_radius),
            "border_width": _clamp_int(self.border_width, 0, 2, base.border_width),
            "accent_tint_pct": _clamp_int(self.accent_tint_pct, 0, 100, base.accent_tint_pct),
            "density": self.density if self.density in VALID_DENSITIES else base.density,
            "font_family": self.font_family if self.font_family in VALID_FONTS else base.font_family,
            "font_size": _clamp_int(self.font_size, 11, 16, base.font_size),
            "toggle_style": (
                self.toggle_style if self.toggle_style in VALID_TOGGLE_STYLES else base.toggle_style
            ),
        }
        for col in COLOR_FIELDS:
            kwargs[col] = normalize_hex(getattr(self, col), getattr(base, col))
        return ThemeConfig(**kwargs)

    def copy(self, **overrides: Any) -> ThemeConfig:
        valid_names = {f.name for f in fields(self)}
        filtered = {k: v for k, v in overrides.items() if k in valid_names}
        return replace(self, **filtered).sanitized(fallback=self)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], fallback: ThemeConfig | None = None) -> ThemeConfig:
        base = fallback or DEFAULT_THEME
        if not isinstance(data, dict):
            return base.copy()
        valid_names = {f.name for f in fields(cls)}
        merged = base.to_dict()
        for k, v in data.items():
            if k in valid_names:
                merged[k] = v
        return cls(**merged).sanitized(fallback=base)


BUILTIN_PRESETS: list[ThemeConfig] = [
    ThemeConfig(
        name="Crimson Forge",
        bg_canvas="#0D0A0C",
        bg_surface="#120D11",
        bg_card="#171216",
        border_color="#2D2129",
        accent_primary="#F43F5E",
        accent_secondary="#F59E0B",
        text_primary="#F5F3F4",
        text_muted="#A1939B",
        safe_color="#10B981",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Emerald Pulse",
        bg_canvas="#080E0C",
        bg_surface="#0C1411",
        bg_card="#101A16",
        border_color="#1D3129",
        accent_primary="#10B981",
        accent_secondary="#34D399",
        text_primary="#ECFDF5",
        text_muted="#8FA89C",
        safe_color="#22C55E",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Amethyst Neon",
        bg_canvas="#0C0A14",
        bg_surface="#100D1B",
        bg_card="#151224",
        border_color="#2A2344",
        accent_primary="#A855F7",
        accent_secondary="#EC4899",
        text_primary="#F5F3FF",
        text_muted="#9D93B8",
        safe_color="#10B981",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Solar Amber",
        bg_canvas="#100D09",
        bg_surface="#15110C",
        bg_card="#1B1610",
        border_color="#352A1D",
        accent_primary="#F59E0B",
        accent_secondary="#FB923C",
        text_primary="#FFFBEB",
        text_muted="#B0A08A",
        safe_color="#22C55E",
        caution_color="#F97316",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Sakura Rose",
        bg_canvas="#120B10",
        bg_surface="#170F15",
        bg_card="#1D131A",
        border_color="#382331",
        accent_primary="#EC4899",
        accent_secondary="#F472B6",
        text_primary="#FDF2F8",
        text_muted="#B093A3",
        safe_color="#10B981",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Monochrome Stealth",
        bg_canvas="#0A0A0B",
        bg_surface="#101012",
        bg_card="#141416",
        border_color="#27272A",
        accent_primary="#E4E4E7",
        accent_secondary="#A1A1AA",
        text_primary="#FAFAFA",
        text_muted="#A1A1AA",
        safe_color="#22C55E",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Cyber Lime",
        bg_canvas="#0A0E09",
        bg_surface="#0E140D",
        bg_card="#131A11",
        border_color="#253321",
        accent_primary="#84CC16",
        accent_secondary="#A3E635",
        text_primary="#F7FEE7",
        text_muted="#97A88D",
        safe_color="#22C55E",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
    ThemeConfig(
        name="Arctic Cyan (Classic)",
        bg_canvas="#0B0F17",
        bg_surface="#0E1420",
        bg_card="#121826",
        border_color="#1F2A40",
        accent_primary="#00E5FF",
        accent_secondary="#38BDF8",
        text_primary="#E5E7EB",
        text_muted="#94A3B8",
        safe_color="#10B981",
        caution_color="#F59E0B",
        danger_color="#EF4444",
    ),
]

DEFAULT_THEME: ThemeConfig = BUILTIN_PRESETS[0]
_BUILTIN_MAP: dict[str, ThemeConfig] = {p.name: p for p in BUILTIN_PRESETS}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class ThemeManager:
    """Manages active theme, built-in presets, custom presets, persistence, and JSON import/export."""

    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir)
        self.settings_path = self.data_dir / "theme_settings.json"
        self._custom_presets: dict[str, ThemeConfig] = {}
        self._active_preset_name: str = DEFAULT_THEME_NAME
        self._active_theme: ThemeConfig = DEFAULT_THEME.copy()
        self.load()

    def load(self) -> None:
        if not self.settings_path.exists():
            self._custom_presets = {}
            self._active_preset_name = DEFAULT_THEME_NAME
            self._active_theme = DEFAULT_THEME.copy()
            return
        try:
            raw = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._custom_presets = {}
            self._active_preset_name = DEFAULT_THEME_NAME
            self._active_theme = DEFAULT_THEME.copy()
            return

        custom: dict[str, ThemeConfig] = {}
        raw_custom = raw.get("custom_presets")
        if isinstance(raw_custom, dict):
            for name, cfg_dict in raw_custom.items():
                if not isinstance(cfg_dict, dict) or not str(name).strip():
                    continue
                clean_name = str(name).strip()
                if clean_name in _BUILTIN_MAP:
                    continue
                cfg = ThemeConfig.from_dict(cfg_dict, fallback=DEFAULT_THEME)
                custom[clean_name] = cfg.copy(name=clean_name, is_custom=True)
        self._custom_presets = custom

        preset_name = str(raw.get("active_preset_name") or DEFAULT_THEME_NAME)
        if preset_name not in _BUILTIN_MAP and preset_name not in self._custom_presets:
            preset_name = DEFAULT_THEME_NAME
        self._active_preset_name = preset_name

        base_preset = self.get_preset(preset_name) or DEFAULT_THEME
        active_raw = raw.get("active_theme")
        if isinstance(active_raw, dict):
            self._active_theme = ThemeConfig.from_dict(active_raw, fallback=base_preset)
        else:
            self._active_theme = base_preset.copy()

    def save(self) -> None:
        payload = {
            "version": 1,
            "active_preset_name": self._active_preset_name,
            "active_theme": self._active_theme.to_dict(),
            "custom_presets": {
                name: cfg.to_dict() for name, cfg in self._custom_presets.items()
            },
        }
        _atomic_write_json(self.settings_path, payload)

    def get_builtin_presets(self) -> list[ThemeConfig]:
        return [p.copy() for p in BUILTIN_PRESETS]

    def get_custom_presets(self) -> list[ThemeConfig]:
        return [p.copy() for p in self._custom_presets.values()]

    def get_all_presets(self) -> list[ThemeConfig]:
        return self.get_builtin_presets() + self.get_custom_presets()

    def get_preset(self, name: str) -> ThemeConfig | None:
        if name in _BUILTIN_MAP:
            return _BUILTIN_MAP[name].copy()
        if name in self._custom_presets:
            return self._custom_presets[name].copy()
        return None

    def get_active_preset_name(self) -> str:
        return self._active_preset_name

    def get_active_theme(self) -> ThemeConfig:
        return self._active_theme.copy()

    def is_builtin(self, name: str) -> bool:
        return name in _BUILTIN_MAP

    def select_preset(self, name: str) -> ThemeConfig:
        preset = self.get_preset(name)
        if preset is None:
            raise KeyError(f"Unknown theme preset: {name!r}")
        self._active_preset_name = preset.name
        self._active_theme = preset.copy()
        self.save()
        return self.get_active_theme()

    def update_current(self, **kwargs: Any) -> ThemeConfig:
        self._active_theme = self._active_theme.copy(**kwargs)
        self.save()
        return self.get_active_theme()

    def save_custom_preset(self, name: str, cfg: ThemeConfig | None = None) -> ThemeConfig:
        clean_name = str(name).strip()
        if not clean_name:
            raise ValueError("Preset name cannot be empty.")
        if clean_name in _BUILTIN_MAP:
            raise ValueError(f"Cannot overwrite built-in preset {clean_name!r}. Choose a different name.")
        source = cfg if cfg is not None else self._active_theme
        saved = source.copy(name=clean_name, is_custom=True)
        self._custom_presets[clean_name] = saved
        self._active_preset_name = clean_name
        self._active_theme = saved.copy()
        self.save()
        return saved.copy()

    def delete_custom_preset(self, name: str) -> bool:
        if name in _BUILTIN_MAP or name not in self._custom_presets:
            return False
        del self._custom_presets[name]
        if self._active_preset_name == name:
            self._active_preset_name = DEFAULT_THEME_NAME
            self._active_theme = DEFAULT_THEME.copy()
        self.save()
        return True

    def reset_current_preset(self) -> ThemeConfig:
        base = self.get_preset(self._active_preset_name) or DEFAULT_THEME
        self._active_preset_name = base.name
        self._active_theme = base.copy()
        self.save()
        return self.get_active_theme()

    def export_theme(self, path: Path | str, cfg: ThemeConfig | None = None) -> Path:
        target = Path(path)
        source = cfg if cfg is not None else self._active_theme
        _atomic_write_json(target, source.to_dict())
        return target

    def import_theme(self, path: Path | str, save_as_custom: bool = True) -> ThemeConfig:
        src = Path(path)
        raw = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Theme JSON must be an object.")
        if "active_theme" in raw and isinstance(raw["active_theme"], dict):
            raw = raw["active_theme"]
        imported = ThemeConfig.from_dict(raw, fallback=DEFAULT_THEME)
        if save_as_custom:
            target_name = imported.name
            if target_name in _BUILTIN_MAP or not target_name.strip():
                target_name = f"{imported.name} (Imported)"
            return self.save_custom_preset(target_name, imported)
        self._active_theme = imported.copy()
        if imported.name in _BUILTIN_MAP:
            self._active_preset_name = imported.name
        self.save()
        return self.get_active_theme()
