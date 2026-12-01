"""Crop flow through the real UI: crop with a locked ratio, apply, save, re-edit from the library.

Run: QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/x PYTHONPATH=. .venv/bin/python tests/crop_flow.py <image> <outdir>
"""
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QSettings
from PySide6.QtWidgets import QApplication

QSettings("WallUp", "WallUp").clear()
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


ed, cv = w.editor, w.editor.canvas
ed.size.setCurrentIndex(ed.size.findData("3840x2160"))
w.open_path(img)
pump(lambda: ed.src is not None and ed.canvas.after is not None)
ed._turn(-1)  # rotated, so the crop must map back to the unrotated source
ed._crop_start()
ed.aspect.setCurrentIndex(ed.aspect.findText("16:9"))
r = cv._crop_px()
cv._drag_crop("tl", r.topLeft(), list(cv.crop), r.topLeft() + QPointF(r.width() * 0.3, 0))
app.processEvents()
w.grab().save(str(out / "crop_mode.png"))
shown = list(cv.crop)
sw, sh = (shown[2] - shown[0]) * cv.out_w, (shown[3] - shown[1]) * cv.out_h
assert abs(sw / sh - 16 / 9) < 0.01, sw / sh
ed._crop_apply()
assert not ed._cropping and ed.p.crop != (0, 0, 1, 1)
pump(lambda: "cropped to" in ed.info.text() and cv.after.width() == 3840, 30)
print("info:", ed.info.text().replace("\n", " | "))
w.grab().save(str(out / "crop_applied.png"))
crop, rot = ed.p.crop, ed.p.rotate

saved = []
w.save_to_library(then=saved.append)
pump(lambda: saved and w.lib.edit_for(saved[0]), 30)
print("saved:", saved[0].name, "original:", w.lib.edit_for(saved[0])[0].name)

w.open_path(img)  # something else, then re-edit the saved one
pump(lambda: ed.p.crop == (0, 0, 1, 1) and ed.p.rotate == 0)
w.edit_from_library(saved[0])
pump(lambda: ed.p.crop == crop)
assert ed.p.rotate == rot and ed.src.shape[:2] == (ed.src.shape[0], ed.src.shape[1])
print("re-edit restored crop", crop, "rotate", rot, "src", ed.src.shape)
ed._crop_start()
ed._crop_end()  # cancel keeps the crop
assert ed.p.crop == crop
print("OK")
