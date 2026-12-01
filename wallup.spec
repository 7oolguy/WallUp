# PyInstaller spec: `pyinstaller wallup.spec` -> dist/WallUp.app (macOS) or dist/WallUp/ (Windows).
# Model weights are not bundled; the app downloads them on first use (SHA-256 checked).
import sys

from wallup import __version__  # single source of truth for the bundle version

# Qt modules the app never touches; dropping them saves ~150 MB.
EXCLUDES = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
            "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts",
            "PySide6.QtDataVisualization", "PySide6.QtBluetooth", "PySide6.QtSql", "PySide6.QtTest",
            "tkinter", "matplotlib"]

# Icons come from tools/make_icon.py; icon.png is also bundled for the window/taskbar icon.
a = Analysis(["run_wallup.py"], pathex=["."], excludes=EXCLUDES, datas=[("assets/icon.png", "assets")],
             hiddenimports=["AppKit", "Foundation"] if sys.platform == "darwin" else ["comtypes.client"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="WallUp", console=False,
          argv_emulation=False, target_arch=None, icon="assets/icon.ico")
coll = COLLECT(exe, a.binaries, a.datas, name="WallUp")

if sys.platform == "darwin":
    app = BUNDLE(coll, name="WallUp.app", bundle_identifier="dev.doneforyou.wallup", icon="assets/icon.icns",
                 info_plist={"CFBundleShortVersionString": __version__, "CFBundleVersion": __version__, "NSHighResolutionCapable": True})
