"""Headless UI smoke test: load, wait for AI, compare view, save to library, grab screenshots.

Run: QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/x .venv/bin/python tests/ui_smoke.py <image> <outdir>
"""
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

QSettings("WallUp", "WallUp").clear()  # isolated defaults
app = QApplication(sys.argv)
from wallup.ui.main_window import MainWindow  # noqa: E402

img, out = Path(sys.argv[1]), Path(sys.argv[2])
w = MainWindow()
w.resize(1500, 950)
w.show()


def pump(cond, timeout=30):
    t = time.time()
    while not cond():
        app.processEvents()
        if time.time() - t > timeout:
            raise TimeoutError
        time.sleep(0.01)


ed = w.editor
ed.size.setCurrentIndex(ed.size.findData("3840x2160"))
w.open_path(img)
pump(lambda: ed.src is not None)
pump(lambda: ed.ai_key() in ed.ai_cache)
ed._schedule(full_delay=0)
time.sleep(0.2)
pump(lambda: ed.canvas.after is not None and ed.canvas.after.width() == 3840 and "AI Photo" in ed.info.text(), 15)
print("info:", ed.info.text().replace("\n", " | "))
w.grab().save(str(out / "ui_edit.png"))

ed.compare.setChecked(True)
time.sleep(0.6)
pump(lambda: ed.canvas.before is not None and ed.canvas.before.width() == 3840, 15)
ed.canvas.actual_size()
app.processEvents()
w.grab().save(str(out / "ui_compare.png"))

saved = []
w.save_to_library(then=saved.append)
pump(lambda: saved, 30)
from PIL import Image  # noqa: E402
print("saved:", saved[0], Image.open(saved[0]).size)
w.tabs.setCurrentWidget(w.library)
time.sleep(0.5)
pump(lambda: True)
for _ in range(50):
    app.processEvents()
    time.sleep(0.02)
w.grab().save(str(out / "ui_library.png"))
print("displays:", [(d.name, d.width, d.height) for d in w.displays])
