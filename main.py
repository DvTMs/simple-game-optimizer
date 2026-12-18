"""Entry point for Windows Game Optimizer."""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from ui.main_window import MainWindow
from ui.theme import DARK_QSS


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("Windows Game Optimizer")
    app.setStyleSheet(DARK_QSS)

    if getattr(sys, "frozen", False):
        base_dir = Path(sys.executable).resolve().parent
    else:
        base_dir = Path(__file__).resolve().parent
    window = MainWindow(base_dir=base_dir, auto_refresh=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
