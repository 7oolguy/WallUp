"""Preview flow with the OS wallpaper calls stubbed: Keep moves the temp file into the
library and re-points the wallpaper; Revert restores the snapshot and deletes the temp file.

Run: QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/x .venv/bin/python tests/preview_flow.py <image>
"""
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

QSettings("WallUp", "WallUp").clear()
app = QApplication(sys.argv)
from wallup.ui import main_window as mw  # noqa: E402

calls = []
mw.snapshot = lambda d: [("screen", "/old.png", {})]
mw.set_wallpaper = lambda p, d=None: calls.append(("set", Path(p)))
mw.restore = lambda snap: calls.append(("restore", snap))


def pump(cond, timeout=30):
    t = time.time()
    while not cond():
        app.processEvents()
        assert time.time() - t < timeout, "timeout"
        time.sleep(0.01)


w = mw.MainWindow()
w.show()
ed = w.editor
ed.size.setCurrentIndex(ed.size.findData("1920x1080"))
w.open_path(Path(sys.argv[1]))
pump(lambda: ed.src is not None and ed.ai_key() in ed.ai_cache)

# 1) preview then revert
w.preview_from_editor(None)
pump(lambda: w._preview is not None)
tmp = w._preview["path"]
assert tmp.exists() and calls[-1] == ("set", tmp), calls
w._end_preview(keep=False)
assert calls[-1][0] == "restore" and not tmp.exists(), calls
print("revert ok")

# 2) preview then keep
n_before = len(w.lib.items())
w.preview_from_editor(w.displays[-1])
pump(lambda: w._preview is not None)
tmp = w._preview["path"]
w._end_preview(keep=True)
items = w.lib.items()
assert len(items) == n_before + 1 and not tmp.exists(), (items, tmp)
assert calls[-1] == ("set", items[0]), calls
pump(lambda: w.lib.edit_for(items[0]))  # original + edit recorded in the background
print("keep ok ->", items[0].name)

# 3) preview from library, closing the window reverts
w._start_preview(items[0], None, temp=False)
w.close()
assert calls[-1][0] == "restore" and items[0].exists()
print("close reverts ok")
