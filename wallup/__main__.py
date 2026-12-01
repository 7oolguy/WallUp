import sys


def main():
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("WallUp")
    app.setOrganizationName("WallUp")
    w = MainWindow()
    w.show()
    # Optional: open a file passed on the command line.
    if len(sys.argv) > 1:
        from pathlib import Path
        w.open_path(Path(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
