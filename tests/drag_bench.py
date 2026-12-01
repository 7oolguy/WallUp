"""Simulated reframe drag (60 events/s for 1 s): how many preview frames, and how stale.

Run: QT_QPA_PLATFORM=offscreen .venv/bin/python tests/drag_bench.py <image>
"""
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

QSettings("WallUp", "WallUp").clear()
app = QApplication(sys.argv)
from wallup.ui.main_window import MainWindow  # noqa: E402

w = MainWindow()
w.show()
ed = w.editor


def pump(cond, timeout=30):
    t = time.time()
    while not cond():
        app.processEvents()
        assert time.time() - t < timeout
        time.sleep(0.002)


ed.size.setCurrentIndex(ed.size.findData("3840x2160"))
w.open_path(Path(sys.argv[1]))
pump(lambda: ed.src is not None and ed.ai_key() in ed.ai_cache)
pump(lambda: not any(ed._busy.values()))
for compare in (False, True):
    ed.compare.setChecked(compare)
    pump(lambda: not any(ed._busy.values()))
    frames, shown0 = 0, ed._shown
    last = ed._shown
    t0 = time.perf_counter()
    ed.canvas._drag = ("reframe", None)  # pretend the mouse is down
    for i in range(60):
        ed._reframe(-3.0, 0.0)
        end = time.perf_counter() + 1 / 60
        while time.perf_counter() < end:
            app.processEvents()
            if ed._shown != last:
                frames, last = frames + 1, ed._shown
    t_last = time.perf_counter()
    pump(lambda: ed._shown == ed._ver)
    lag = (time.perf_counter() - t_last) * 1000
    ed.canvas._drag = None
    print(f"compare={compare}: {frames} preview frames in 1 s, last frame {lag:.0f} ms after the mouse stopped")
# adjustment slider sweep
t = time.perf_counter()
for i in range(20):
    ed.adj["exposure"].s.setValue(ed.adj["exposure"].s.value() + 1)
    app.processEvents()
pump(lambda: ed._shown == ed._ver)
print(f"20 exposure steps settled in {(time.perf_counter() - t) * 1000:.0f} ms; exposure = {ed.p.exposure:+.1f} EV")
