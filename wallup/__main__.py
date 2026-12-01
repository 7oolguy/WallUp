import sys
from pathlib import Path


def _icon_path() -> Path:
    """assets/icon.png from the source tree, or from the PyInstaller bundle (sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "icon.png"


def main():
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("WallUp")
    app.setOrganizationName("WallUp")
    if _icon_path().is_file():  # Dock icon when run from source; Windows taskbar/title bar
        app.setWindowIcon(QIcon(str(_icon_path())))
    w = MainWindow()
    w.show()
    # Optional: open a file passed on the command line.
    if len(sys.argv) > 1:
        w.open_path(Path(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
