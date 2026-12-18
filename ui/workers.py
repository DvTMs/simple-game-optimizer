"""Background QThread worker utilities so OS/PowerShell operations never freeze the UI."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QThread, pyqtSignal


class WorkerThread(QThread):
    """Runs any callable off the GUI thread and emits finished_ok / failed."""

    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)
    progress = pyqtSignal(int, int, str)

    def __init__(self, fn: Callable[..., Any], *args: Any, pass_progress: bool = False, **kwargs: Any) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._pass_progress = pass_progress

    def run(self) -> None:
        try:
            if self._pass_progress:
                self._kwargs["progress_cb"] = lambda cur, tot, msg: self.progress.emit(cur, tot, msg)
            result = self._fn(*self._args, **self._kwargs)
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
