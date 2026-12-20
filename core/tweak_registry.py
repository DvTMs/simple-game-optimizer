"""Tweak data models and orchestrator for live reading, applying, and reverting."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from core.backup_manager import BackupManager
from core.system_backend import SystemBackend


@dataclass(slots=True)
class TweakState:
    enabled: bool
    status_text: str
    raw: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    selected_option: str | None = None


@dataclass(slots=True)
class OperationResult:
    ok: bool
    message: str
    requires_reboot: bool = False


@dataclass
class TweakItem:
    id: str
    name: str
    category: str
    subcategory: str
    risk: str  # "Safe" | "Caution"
    requires_admin: bool
    requires_reboot: bool
    description: str
    technical_details: str
    read_fn: Callable[[], TweakState]
    apply_fn: Callable[..., OperationResult]
    revert_fn: Callable[[], OperationResult]
    options: list[str] | None = None
    default_option: str | None = None
    gpu_vendor: str | None = None  # "NVIDIA" | "AMD" | None
    what_it_does: str = ""
    example: str = ""
    warning: str = ""


class TweakManager:
    """Central registry for all reversible Windows, Network, and GPU tweaks."""

    def __init__(self, backend: SystemBackend, backup: BackupManager) -> None:
        self.backend = backend
        self.backup = backup
        self._tweaks: dict[str, TweakItem] = {}
        self._order: list[str] = []
        self._extra_undo_handlers: list[tuple[str, Callable[[], OperationResult]]] = []

    def register(self, item: TweakItem) -> None:
        if item.id not in self._tweaks:
            self._order.append(item.id)
        self._tweaks[item.id] = item

    def register_extra_undo(
        self, label: str, fn: Callable[[], OperationResult]
    ) -> None:
        self._extra_undo_handlers.append((label, fn))

    def get(self, tweak_id: str) -> TweakItem | None:
        return self._tweaks.get(tweak_id)

    def all_tweaks(self) -> list[TweakItem]:
        return [self._tweaks[tid] for tid in self._order]

    def by_category(self, category: str) -> list[TweakItem]:
        return [self._tweaks[tid] for tid in self._order if self._tweaks[tid].category == category]

    def refresh_tweak(self, tweak_id: str) -> TweakState:
        item = self._tweaks.get(tweak_id)
        if not item:
            return TweakState(False, "Unknown tweak", error=f"Missing {tweak_id}")
        try:
            return item.read_fn()
        except Exception as exc:
            return TweakState(False, "Read Error", error=str(exc))

    def refresh_all(self) -> dict[str, TweakState]:
        return {tid: self.refresh_tweak(tid) for tid in self._order}

    def apply_tweak(
        self, tweak_id: str, option: str | None = None
    ) -> OperationResult:
        item = self._tweaks.get(tweak_id)
        if not item:
            return OperationResult(False, f"Unknown tweak: {tweak_id}")
        if item.requires_admin and not self.backend.is_admin():
            msg = f"'{item.name}' requires Administrator privileges. Restart as Admin to apply."
            self.backend.log("WARN", item.name, msg)
            return OperationResult(False, msg)

        try:
            if option is not None and item.options:
                res = item.apply_fn(option)
            else:
                res = item.apply_fn()
        except Exception as exc:
            res = OperationResult(False, f"Failed to apply {item.name}: {exc}")

        level = "INFO" if res.ok else "ERROR"
        self.backend.log(level, f"Apply: {item.name}", res.message)
        return res

    def revert_tweak(self, tweak_id: str) -> OperationResult:
        item = self._tweaks.get(tweak_id)
        if not item:
            return OperationResult(False, f"Unknown tweak: {tweak_id}")
        if item.requires_admin and not self.backend.is_admin():
            msg = f"'{item.name}' requires Administrator privileges to revert."
            self.backend.log("WARN", item.name, msg)
            return OperationResult(False, msg)

        try:
            res = item.revert_fn()
        except Exception as exc:
            res = OperationResult(False, f"Failed to revert {item.name}: {exc}")

        level = "INFO" if res.ok else "ERROR"
        self.backend.log(level, f"Revert: {item.name}", res.message)
        return res

    def apply_all_safe(
        self,
        include_gpu_vendor: str | None = None,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> list[tuple[str, OperationResult]]:
        """Apply all Safe-labeled tweaks (skipping Caution tweaks and non-matching GPUs)."""
        candidates: list[TweakItem] = []
        for item in self.all_tweaks():
            if item.risk != "Safe":
                continue
            if item.gpu_vendor is not None:
                if not include_gpu_vendor or item.gpu_vendor != include_gpu_vendor:
                    continue
            candidates.append(item)

        results: list[tuple[str, OperationResult]] = []
        total = len(candidates)
        for idx, item in enumerate(candidates, start=1):
            if progress_cb:
                progress_cb(idx, total, item.name)
            opt = item.default_option if item.options else None
            res = self.apply_tweak(item.id, option=opt)
            results.append((item.id, res))
        return results

    def undo_all(
        self,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> list[tuple[str, OperationResult]]:
        """Revert every tweak currently tracked in BackupManager plus extra handlers."""
        modified_ids = [
            tid for tid in self.backup.list_modified_ids() if tid in self._tweaks
        ]
        total = len(modified_ids) + len(self._extra_undo_handlers)
        results: list[tuple[str, OperationResult]] = []
        step = 0

        for tid in modified_ids:
            step += 1
            item = self._tweaks[tid]
            if progress_cb:
                progress_cb(step, total, f"Reverting {item.name}")
            res = self.revert_tweak(tid)
            results.append((tid, res))

        for label, handler in self._extra_undo_handlers:
            step += 1
            if progress_cb:
                progress_cb(step, total, f"Reverting {label}")
            try:
                res = handler()
            except Exception as exc:
                res = OperationResult(False, f"{label}: {exc}")
            self.backend.log("INFO" if res.ok else "WARN", f"Undo: {label}", res.message)
            results.append((label, res))

        return results
