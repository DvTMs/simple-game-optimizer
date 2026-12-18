"""Atomic JSON backup and restore state manager for Windows Game Optimizer."""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BackupManager:
    """Stores original Windows state before tweaks are applied.

    Follows the First-Touch Baseline Rule: once a tweak's original state has been
    captured, repeat toggles will not overwrite that genuine pre-optimizer baseline.
    """

    SCHEMA_VERSION = 1

    def __init__(self, backup_path: str | Path) -> None:
        self.backup_path = Path(backup_path)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load_or_init()

    def _empty_store(self) -> dict[str, Any]:
        now = _utc_now_iso()
        return {
            "version": self.SCHEMA_VERSION,
            "created_at": now,
            "updated_at": now,
            "last_restore_point": None,
            "entries": {},
        }

    def _load_or_init(self) -> dict[str, Any]:
        if not self.backup_path.exists():
            return self._empty_store()
        try:
            raw = json.loads(self.backup_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("entries"), dict):
                raw.setdefault("version", self.SCHEMA_VERSION)
                raw.setdefault("created_at", _utc_now_iso())
                raw.setdefault("updated_at", _utc_now_iso())
                raw.setdefault("last_restore_point", None)
                return raw
        except (OSError, json.JSONDecodeError):
            pass
        return self._empty_store()

    def _save(self) -> None:
        self.backup_path.parent.mkdir(parents=True, exist_ok=True)
        self._data["updated_at"] = _utc_now_iso()
        tmp_path = self.backup_path.with_suffix(self.backup_path.suffix + ".tmp")
        payload = json.dumps(self._data, indent=2, sort_keys=False)
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.backup_path)

    def has_baseline(self, tweak_id: str) -> bool:
        with self._lock:
            return tweak_id in self._data["entries"]

    def capture_baseline(self, tweak_id: str, original_state: dict[str, Any]) -> bool:
        """Capture original state only if not already recorded.

        Returns True if a new baseline was captured, False if one already existed.
        """
        with self._lock:
            if tweak_id in self._data["entries"]:
                return False
            self._data["entries"][tweak_id] = {
                "captured_at": _utc_now_iso(),
                "applied": False,
                "original": copy.deepcopy(original_state),
            }
            self._save()
            return True

    def get_baseline(self, tweak_id: str) -> dict[str, Any] | None:
        with self._lock:
            entry = self._data["entries"].get(tweak_id)
            if not entry:
                return None
            return copy.deepcopy(entry.get("original"))

    def set_metadata(self, tweak_id: str, key: str, value: Any) -> None:
        """Store auxiliary non-baseline metadata under an existing or new entry."""
        with self._lock:
            entry = self._data["entries"].setdefault(
                tweak_id,
                {"captured_at": _utc_now_iso(), "applied": False, "original": {}},
            )
            entry[key] = copy.deepcopy(value)
            self._save()

    def get_metadata(self, tweak_id: str, key: str, default: Any = None) -> Any:
        with self._lock:
            entry = self._data["entries"].get(tweak_id)
            if not entry or key not in entry:
                return default
            return copy.deepcopy(entry[key])

    def mark_applied(self, tweak_id: str, applied: bool = True) -> None:
        with self._lock:
            if tweak_id not in self._data["entries"]:
                self._data["entries"][tweak_id] = {
                    "captured_at": _utc_now_iso(),
                    "applied": applied,
                    "original": {},
                }
            else:
                self._data["entries"][tweak_id]["applied"] = applied
            self._save()

    def is_applied(self, tweak_id: str) -> bool:
        with self._lock:
            entry = self._data["entries"].get(tweak_id)
            return bool(entry and entry.get("applied"))

    def clear_entry(self, tweak_id: str) -> None:
        with self._lock:
            if tweak_id in self._data["entries"]:
                del self._data["entries"][tweak_id]
                self._save()

    def list_modified_ids(self) -> list[str]:
        """Return tweak IDs currently recorded in the backup store."""
        with self._lock:
            return list(self._data["entries"].keys())

    def record_restore_point(self, description: str) -> None:
        with self._lock:
            self._data["last_restore_point"] = {
                "description": description,
                "timestamp": _utc_now_iso(),
            }
            self._save()

    def get_last_restore_point(self) -> dict[str, str] | None:
        with self._lock:
            rp = self._data.get("last_restore_point")
            return copy.deepcopy(rp) if rp else None

    def export_snapshot(self, dest_path: str | Path | None = None) -> str:
        with self._lock:
            payload = json.dumps(self._data, indent=2, sort_keys=False)
            if dest_path is not None:
                target = Path(dest_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(payload, encoding="utf-8")
            return payload
