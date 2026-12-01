"""Editor page: upscale settings, output size, framing, adjustments, live preview."""
from __future__ import annotations

import time
from dataclasses import asdict, fields

import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox, QToolButton,
                               QSplitter, QVBoxLayout, QWidget)

from .. import engine, models, pipeline as pl, sources
from ..wallpaper import Display
from . import workers
from .canvas import Canvas, to_qimage

DRAFT_W = 1280     # live-preview width while dragging/adjusting; full size follows when idle
PROXY_MAX = 2400   # long side of the cached downscaled copy that drafts are rendered from
FULL = (0.0, 0.0, 1.0, 1.0)
# Crop ratios: None = free, "out" = output size, "orig" = the image's own shape.
ASPECTS = [("Free", None), ("Output size", "out"), ("Original", "orig"), ("16:9", 16 / 9), ("16:10", 1.6),
           ("21:9", 21 / 9), ("4:3", 4 / 3), ("3:2", 1.5), ("1:1", 1.0), ("9:16", 9 / 16)]


class _Slider(QSlider):
    """Ignores the mouse wheel unless focused, so scrolling the panel never nudges a value."""

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class Slider(QWidget):
    """[−] slider [+] value. Moves in fixed `step`s; buttons auto-repeat; double-click resets."""

    changed = Signal()
    released = Signal()

    def __init__(self, lo: float, hi: float, default: float, step: float, fmt: str = "{:+.0%}"):
        super().__init__()
        self.lo, self.default, self.step, self.fmt = lo, default, step, fmt
        self.s = _Slider(Qt.Orientation.Horizontal)
        self.s.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.s.setRange(0, round((hi - lo) / step))
        self.s.setPageStep(max(1, self.s.maximum() // 10))
        self.v = QLabel()
        self.v.setMinimumWidth(58)
        self.v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for text, d in (("−", -1), (None, 0), ("+", 1)):
            if text is None:
                lay.addWidget(self.s, 1)
                continue
            b = QToolButton()
            b.setText(text)
            b.setAutoRepeat(True)
            b.setAutoRepeatDelay(350)
            b.setAutoRepeatInterval(70)
            b.setFixedWidth(26)
            b.clicked.connect(lambda _=False, d=d: self.s.setValue(self.s.value() + d))
            b.released.connect(self.released)
            lay.addWidget(b)
        lay.addWidget(self.v)
        self.s.valueChanged.connect(self._moved)
        self.s.sliderReleased.connect(self.released)
        self.set(default)

    def value(self) -> float:
        return round(self.lo + self.s.value() * self.step, 6)

    def set(self, v: float):
        self.s.setValue(round((v - self.lo) / self.step))
        self.v.setText(self.fmt.format(self.value()))

    def _moved(self):
        self.v.setText(self.fmt.format(self.value()))
        self.changed.emit()

    def mouseDoubleClickEvent(self, _):
        self.set(self.default)


class Editor(QWidget):
    status = Signal(str)

    def __init__(self, upscaler: engine.Upscaler, displays: list[Display], parent=None):
        super().__init__(parent)
        self.up = upscaler
        self.displays = displays
        self.settings = QSettings("WallUp", "WallUp")
        self.src: np.ndarray | None = None
        self.name = "wallpaper"
        self.p = pl.Params()
        self.ai_cache: dict[tuple, np.ndarray] = {}
        self._ai_running: tuple | None = None
        self._ai_info = ""
        self._cropping = False  # crop mode: canvas shows the whole image with a crop box
        # Render scheduling: every edit bumps _ver. Drafts and full-size renders each have one
        # slot; while a slot is busy only the newest request waits, older ones are dropped.
        self._ver = self._shown = 0
        self._busy = {"draft": False, "full": False}
        self._want = {"draft": False, "full": False}
        self._proxies: dict[tuple, tuple[np.ndarray, np.ndarray]] = {}
        # Separate threads: AI, drafts and full renders never wait on each other.
        self.ai_pool = QThreadPool(self)
        self.pools = {"draft": QThreadPool(self), "full": QThreadPool(self)}
        for pool in (self.ai_pool, *self.pools.values()):
            pool.setMaxThreadCount(1)

        self.canvas = Canvas()
        self.canvas.reframed.connect(self._reframe)
        self.canvas.dragFinished.connect(lambda: self._full_timer.start(0))

        split = QSplitter()
        split.addWidget(self.canvas)
        split.addWidget(self._build_panel())
        split.setStretchFactor(0, 1)
        split.setSizes([1080, 370])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        self._full_timer = QTimer(self, singleShot=True, interval=300, timeout=lambda: self._request("full"))
        for key, slot in ((Qt.Key.Key_Return, self._crop_apply), (Qt.Key.Key_Enter, self._crop_apply),
                          (Qt.Key.Key_Escape, self._crop_end)):
            QShortcut(QKeySequence(key), self, activated=lambda slot=slot: self._cropping and slot())
        self._restoring = True  # don't let signals fired while restoring overwrite saved values
        self._restore()
        self._restoring = False
        self._read_controls()

    # ---------------------------------------------------------------- panel
    def _build_panel(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)

        g = QGroupBox("AI upscale")
        f = QFormLayout(g)
        self.model = QComboBox()
        for mid, m in models.MODELS.items():
            self.model.addItem(m.label, mid)
            self.model.setItemData(self.model.count() - 1, m.tip, Qt.ItemDataRole.ToolTipRole)
        self.model.addItem("Off (plain resize)", "off")
        self.model.setItemData(self.model.count() - 1, "No AI: a plain Lanczos resize.", Qt.ItemDataRole.ToolTipRole)
        self.denoise = Slider(0, 1, 0.5, 0.1, "{:.0%}")
        self.denoise.setToolTip("Low keeps texture and grain. High cleans JPEG blocks and noise but smooths fine detail.")
        f.addRow("Model", self.model)
        f.addRow("Denoise", self.denoise)
        self.clean = QCheckBox("Clean JPEG artifacts")
        self.clean.setToolTip("Removes compression specks and colour blocks before the AI so it doesn't sharpen them.\n"
                              "Turned on by itself for heavily compressed JPEGs; costs a little fine texture.")
        f.addRow("", self.clean)
        v.addWidget(g)

        g = QGroupBox("Output")
        f = QFormLayout(g)
        self.size = QComboBox()
        for d in self.displays:
            self.size.addItem(f"Screen: {d.name} ({d.width}×{d.height})", f"{d.width}x{d.height}")
        for name, w, h in pl.PRESETS:
            self.size.addItem(f"{name} ({w}×{h})", f"{w}x{h}")
        self.size.addItem("Custom", "custom")
        self.size.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.size.setMinimumContentsLength(16)
        self.cw, self.ch = QSpinBox(), QSpinBox()
        for sb in (self.cw, self.ch):
            sb.setRange(320, 16384)
            sb.setSingleStep(10)
        self.cw.setValue(3840)
        self.ch.setValue(2160)
        custom = QHBoxLayout()
        custom.addWidget(self.cw)
        custom.addWidget(QLabel("×"))
        custom.addWidget(self.ch)
        self.cover, self.fit = QRadioButton("Fill (crop)"), QRadioButton("Fit (blur bars)")
        self.cover.setChecked(True)
        self._mode_group = QButtonGroup(self)
        for b in (self.cover, self.fit):
            self._mode_group.addButton(b)
        modes = QHBoxLayout()
        modes.addWidget(self.cover)
        modes.addWidget(self.fit)
        self.zoom = Slider(1, 3, 1, 0.05, "{:.2f}×")
        self.fmt = QComboBox()
        self.fmt.addItems(["PNG", "JPEG"])
        f.addRow("Size", self.size)
        f.addRow("Custom", custom)
        f.addRow("Mode", modes)
        f.addRow("Zoom", self.zoom)
        f.addRow("Format", self.fmt)
        v.addWidget(g)

        g = QGroupBox("Transform")
        grid = QGridLayout(g)
        self._transform_btns = []
        for i, (text, slot) in enumerate((("Crop…", self._crop_start),
                                          ("Re-center", self._center),
                                          ("Rotate left", lambda: self._turn(1)),
                                          ("Rotate right", lambda: self._turn(-1)),
                                          ("Flip horizontal", lambda: self._flip("h")),
                                          ("Flip vertical", lambda: self._flip("v")))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            grid.addWidget(b, i // 2, i % 2)
            self._transform_btns.append(b)
        # Shown only in crop mode. The original stays untouched; the crop is just a setting.
        self._crop_bar = QWidget()
        cb = QGridLayout(self._crop_bar)
        cb.setContentsMargins(0, 6, 0, 0)
        self.aspect = QComboBox()
        for name, val in ASPECTS:
            self.aspect.addItem(name, val)
        self.aspect.currentIndexChanged.connect(self._aspect_changed)
        cb.addWidget(QLabel("Ratio"), 0, 0)
        cb.addWidget(self.aspect, 0, 1, 1, 2)
        for i, (text, slot) in enumerate((("Apply ⏎", self._crop_apply), ("Cancel", self._crop_end),
                                          ("Reset", self._crop_reset))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            cb.addWidget(b, 1, i)
        self._crop_bar.hide()
        grid.addWidget(self._crop_bar, 3, 0, 1, 2)
        v.addWidget(g)

        g = QGroupBox("Adjust")
        f = QFormLayout(g)
        self.adj = {
            "exposure": Slider(-2, 2, 0, 0.1, "{:+.1f} EV"),
            "contrast": Slider(-1, 1, 0, 0.05),
            "saturation": Slider(-1, 1, 0, 0.05),
            "warmth": Slider(-1, 1, 0, 0.05),
            "sharpen": Slider(0, 1, 0.3, 0.05, "{:.0%}"),
        }
        for k, s in self.adj.items():
            f.addRow(k.capitalize(), s)
        reset = QPushButton("Reset adjustments")
        reset.clicked.connect(self._reset_adjust)
        f.addRow(reset)
        v.addWidget(g)

        g = QGroupBox("View")
        h = QHBoxLayout(g)
        self.compare = QCheckBox("Before / after")
        fitb, onex = QPushButton("Fit"), QPushButton("100%")
        fitb.clicked.connect(self.canvas.fit_view)
        onex.clicked.connect(self.canvas.actual_size)
        h.addWidget(self.compare)
        h.addStretch()
        h.addWidget(fitb)
        h.addWidget(onex)
        v.addWidget(g)

        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet("font-size: 11px;")
        # Word-wrapped labels under-report their height in scroll areas; reserve 4 lines.
        self.info.setMinimumHeight(self.info.fontMetrics().lineSpacing() * 4 + 8)
        self.info.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.info)
        v.addStretch()

        # Wiring: AI settings need a new upscale; everything else only re-renders.
        self.model.currentIndexChanged.connect(self._ai_changed)
        self.denoise.released.connect(self._ai_changed)
        self.clean.toggled.connect(self._ai_changed)
        self.denoise.s.valueChanged.connect(lambda: None if self.denoise.s.isSliderDown() else self._ai_changed())
        self.size.currentIndexChanged.connect(self._size_changed)
        for w in (self.cw, self.ch):
            w.valueChanged.connect(self._changed)
        self.cover.toggled.connect(self._changed)
        self.zoom.changed.connect(self._changed)
        for s in self.adj.values():
            s.changed.connect(self._changed)
        self.compare.toggled.connect(self._compare_toggled)

        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(360)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return scroll

    # ---------------------------------------------------------------- state
    def _read_controls(self):
        size = self.size.currentData() or "custom"
        custom = size == "custom"
        self.cw.setEnabled(custom)
        self.ch.setEnabled(custom)
        w, h = (self.cw.value(), self.ch.value()) if custom else map(int, size.split("x"))
        self.p = self.p.copy(width=w, height=h, mode="cover" if self.cover.isChecked() else "fit",
                             zoom=self.zoom.value(), **{k: s.value() for k, s in self.adj.items()})
        self.zoom.setEnabled(self.p.mode == "cover")
        self.denoise.setEnabled(self.model_id() == "photo")
        self.clean.setEnabled(self.model_id() != "off")
        self.canvas.can_reframe = self.p.mode == "cover"

    def model_id(self) -> str:
        return self.model.currentData()

    def ai_key(self) -> tuple:
        return (self.model_id(), round(self.denoise.value(), 1), self.clean.isChecked())

    def _changed(self, *_):
        self._read_controls()
        self._ensure_ai()
        self._schedule()
        self._save_settings()

    def _size_changed(self, *_):
        self.p = self.p.copy(focus=(0.5, 0.5))
        self._changed()

    def _ai_changed(self, *_):
        self._changed()

    def _compare_toggled(self, on):
        self.canvas.compare = on
        self._schedule(full_delay=0)

    def _turn(self, k):
        self.p = self.p.copy(rotate=(self.p.rotate + k) % 4, focus=(0.5, 0.5))
        self._changed()

    def _flip(self, axis):
        self.p = self.p.copy(**({"flip_h": not self.p.flip_h} if axis == "h" else {"flip_v": not self.p.flip_v}))
        self._changed()

    def _center(self):
        self.p = self.p.copy(focus=(0.5, 0.5))
        self.zoom.set(1.0)
        self._changed()

    def _reset_adjust(self):
        for s in self.adj.values():
            s.set(s.default)
        self._changed()

    # ---------------------------------------------------------------- crop
    def _crop_start(self):
        """Show the whole (uncropped) image with the current crop box over it."""
        if self.src is None or self._cropping:
            return
        self._cropping = True
        self._full_timer.stop()
        base, _ = self._base()
        img = pl.adjust(np.ascontiguousarray(self._proxy(base, self.p)), self.p)
        h, w = pl.orient(self.src, self.p).shape[:2]  # full-res size: ratios and the px readout use it
        self.canvas.compare = False
        self.canvas.crop = list(pl.map_box(self.p.crop, self.p))
        self.canvas.crop_aspect = self._aspect_value()
        self.canvas.set_images(to_qimage(img), None, w, h)
        self.canvas.fit_view()
        for b in self._transform_btns:
            b.setEnabled(False)
        self._crop_bar.show()
        self.status.emit("Crop: drag the corners or edges, drag inside to move. Return applies, Esc cancels.")

    def _aspect_value(self) -> float | None:
        v = self.aspect.currentData()
        if v == "out":
            return self.p.width / self.p.height
        if v == "orig" and self.src is not None:
            h, w = pl.orient(self.src, self.p).shape[:2]
            return w / h
        return v

    def _aspect_changed(self, *_):
        if self._cropping:
            self.canvas.set_crop_aspect(self._aspect_value())

    def _crop_reset(self):
        self.canvas.crop = list(FULL)
        self.canvas.set_crop_aspect(self._aspect_value())

    def _crop_apply(self):
        if not self._cropping:
            return
        box = pl.map_box(self.canvas.crop, self.p, inverse=True)
        full = all(abs(a - b) < 1e-4 for a, b in zip(box, FULL))
        self.p = self.p.copy(crop=FULL if full else tuple(round(c, 6) for c in box), focus=(0.5, 0.5))
        self._crop_end()

    def _crop_end(self):
        """Leave crop mode (Cancel keeps the previous crop) and re-render."""
        if self._crop_close():
            self._changed()
            self.canvas.fit_view()

    def _crop_close(self) -> bool:
        if not self._cropping:
            return False
        self._cropping = False
        self.canvas.crop = None
        self.canvas.compare = self.compare.isChecked()
        for b in self._transform_btns:
            b.setEnabled(True)
        self._crop_bar.hide()
        return True

    def _reframe(self, dx: float, dy: float):
        """Drag moves the picture under a fixed frame, so the crop box moves the other way."""
        if self.src is None:
            return
        h, w = pl.prepare(self.src, self.p).shape[:2]
        x0, y0, x1, y1 = pl.crop_box(w, h, self.p)
        fx = self.p.focus[0] - dx / self.p.width * (x1 - x0)
        fy = self.p.focus[1] - dy / self.p.height * (y1 - y0)
        self.p = self.p.copy(focus=(fx, fy))
        self.p = self.p.copy(focus=pl.clamp_focus(w, h, self.p))
        self._schedule()

    # ---------------------------------------------------------------- image + AI
    def load_image(self, arr: np.ndarray, name: str, record: dict | None = None, quality: int | None = None):
        """record: an edit saved with a library image (see edit_record) to restore on its original.
        quality: estimated JPEG quality; a new image starts on the photo model with denoise to match."""
        self._crop_close()
        self.src, self.name = arr, name
        self.ai_cache.clear()
        self._proxies.clear()
        if record:
            self._apply_record(record)
        else:
            self.p = self.p.copy(focus=(0.5, 0.5), rotate=0, flip_h=False, flip_v=False, crop=FULL)
            # Per image, not remembered: a leftover "Anime" pick wrecks the next photo.
            with QSignalBlocker(self.model), QSignalBlocker(self.denoise.s), QSignalBlocker(self.clean):
                self.model.setCurrentIndex(self.model.findData("photo"))
                self.denoise.set(sources.start_denoise(quality))
                self.clean.setChecked(sources.start_clean(quality))
        self.canvas.after = None
        self._changed()
        self.canvas.fit_view()

    def edit_record(self) -> dict:
        """Everything needed to redo this edit from the original (stored next to library saves)."""
        prm = asdict(self.p)
        prm.pop("extra", None)
        return {"name": self.name, "params": prm, "model": self.model_id(),
                "denoise": self.denoise.value(), "clean": self.clean.isChecked(), "fmt": self.format()}

    def _apply_record(self, rec: dict):
        known = {f.name for f in fields(pl.Params)} - {"extra"}
        prm = {k: v for k, v in rec.get("params", {}).items() if k in known}
        for k in ("focus", "crop"):  # JSON gives lists
            if k in prm:
                prm[k] = tuple(prm[k])
        self.p = pl.Params(**prm)
        # Set controls silently, then one _changed() reads them back into self.p.
        ws = [self.size, self.cw, self.ch, self.cover, self.fit, self.model, self.fmt, self.denoise.s, self.clean, self.zoom.s,
              *(s.s for s in self.adj.values())]
        blockers = [QSignalBlocker(w) for w in ws]
        i = self.model.findData(rec.get("model"))
        if i >= 0:
            self.model.setCurrentIndex(i)
        i = self.fmt.findText(rec.get("fmt", ""))
        if i >= 0:
            self.fmt.setCurrentIndex(i)
        self.denoise.set(float(rec.get("denoise", 0.5)))
        # The library keeps a PNG original, so the JPEG quality is gone: the record remembers it.
        self.clean.setChecked(bool(rec.get("clean", False)))
        i = self.size.findData(f"{self.p.width}x{self.p.height}")
        if i < 0:
            i = self.size.findData("custom")
            self.cw.setValue(self.p.width)
            self.ch.setValue(self.p.height)
        self.size.setCurrentIndex(i)
        (self.fit if self.p.mode == "fit" else self.cover).setChecked(True)
        self.zoom.set(self.p.zoom)
        for k, s in self.adj.items():
            s.set(getattr(self.p, k))
        del blockers

    def _needs_ai(self) -> bool:
        if self.src is None or self.model_id() == "off":
            return False
        h, w = pl.prepare(self.src, self.p).shape[:2]
        return pl.needed_scale(w, h, self.p) > 1.0

    def _ensure_ai(self):
        if not self._needs_ai():
            return
        key = self.ai_key()
        if key in self.ai_cache or self._ai_running == key:
            return
        self._ai_running = key
        src, (mid, den, clean) = self.src, key
        self.canvas.busy = "Upscaling…"
        self.canvas.update()
        t0 = time.perf_counter()

        def job(progress):
            img = pl.ai_input(src)
            return self.up.upscale(pl.preclean(img) if clean else img, mid, den, progress=progress)

        def done(out):
            if src is not self.src:
                return  # a new image was loaded meanwhile
            self.ai_cache[key] = out
            self._ai_info = f"AI {models.MODELS[mid].label} · {time.perf_counter() - t0:.1f} s"
            self._ai_finished()

        def fail(msg):
            self.status.emit(f"Upscale failed: {msg}")
            self._ai_finished()

        workers.run(job, done, fail, lambda v: self._ai_progress(v), pool=self.ai_pool)

    def _ai_progress(self, v):
        self.canvas.busy = f"Upscaling… {v:.0%}"
        self.canvas.update()

    def _ai_finished(self):
        self._ai_running = None
        self.canvas.busy = ""
        self._ensure_ai()  # settings may have changed while it ran
        self._schedule(full_delay=0)

    def _base(self) -> tuple[np.ndarray, bool]:
        """Best available source for the "after" view, and whether it is the AI result."""
        if self._needs_ai() and self.ai_key() in self.ai_cache:
            return self.ai_cache[self.ai_key()], True
        return self.src, False

    # ---------------------------------------------------------------- render
    def _schedule(self, full_delay: int = 300):
        if self.src is None or self._cropping:
            return
        self._ver += 1
        self._request("draft")
        if self.canvas.dragging:
            self._full_timer.stop()  # full size only once the drag ends
        else:
            self._full_timer.start(full_delay)

    def _request(self, kind: str):
        self._want[kind] = True
        if not self._busy[kind]:
            self._start(kind)

    def _proxy(self, img: np.ndarray, p: pl.Params) -> np.ndarray:
        """Oriented, downscaled copy for drafts (rendering from the 4x AI image is the slow part)."""
        key = (id(img), p.rotate % 4, p.flip_h, p.flip_v)
        hit = self._proxies.get(key)
        if hit is not None and hit[0] is img:  # `is` check: ids can be reused after GC
            return hit[1]
        o = pl.orient(img, p)
        h, w = o.shape[:2]
        f = PROXY_MAX / max(h, w)
        prox = np.asarray(Image.fromarray(np.ascontiguousarray(o)).resize(
            (round(w * f), round(h * f)), Image.BILINEAR, reducing_gap=2.0)) if f < 1 else o
        if len(self._proxies) > 6:
            self._proxies.clear()
        self._proxies[key] = (img, prox)
        return prox

    def _start(self, kind: str):
        if self.src is None or not self._want[kind]:
            return
        self._want[kind], self._busy[kind] = False, True
        ver, p, src = self._ver, self.p.copy(), self.src
        base, is_ai = self._base()
        want_before = self.canvas.compare
        draft = kind == "draft"
        ow, oh = p.width, p.height
        if draft and ow > DRAFT_W:
            ow, oh = DRAFT_W, max(1, round(p.height * DRAFT_W / p.width))

        def job():
            a = pl.crop_view(self._proxy(base, p), p) if draft else pl.prepare(base, p)
            after = pl.render(a, p, ow, oh, fast=draft)
            before = None
            if want_before:  # same framing and colour, plain resize of the original
                b = pl.crop_view(self._proxy(src, p), p) if draft else pl.prepare(src, p)
                before = pl.render(b, p, ow, oh, sharpen=False, fast=draft)
            return after, before

        def done(res):
            self._busy[kind] = False
            # Never replace a newer picture with an older one; a full render of the
            # version on screen is fine (it just sharpens the draft).
            if self._cropping:
                pass  # the crop view owns the canvas; the next edit re-renders
            elif ver > self._shown or (ver == self._shown and not draft):
                self._shown = ver
                after, before = res
                self.canvas.set_images(to_qimage(after), to_qimage(before) if before is not None else None,
                                       p.width, p.height)
                self._update_info(is_ai)
            self._start(kind)  # run the newest waiting request, if any

        def fail(m):
            self._busy[kind] = False
            self.status.emit(f"Render failed: {m}")

        workers.run(job, done, fail, pool=self.pools[kind])

    def _update_info(self, is_ai: bool):
        h, w = pl.prepare(self.src, self.p).shape[:2]
        need = pl.needed_scale(w, h, self.p)
        crop = f" cropped to {w}×{h}" if tuple(self.p.crop) != FULL else ""
        lines = [f"Source {self.src.shape[1]}×{self.src.shape[0]}{crop} → {self.p.width}×{self.p.height} "
                 f"(needs {need:.1f}× enlargement)"]
        if need <= 1:
            lines.append("Source is already big enough for this size: AI skipped.")
        elif self.model_id() == "off":
            lines.append("AI off: plain Lanczos resize.")
        elif is_ai:
            lines.append(self._ai_info)
            if need > 4.5:
                lines.append(f"AI gives 4×; the remaining {need / 4:.1f}× is a plain resize, so it may look soft.")
        else:
            lines.append("Waiting for AI… showing a plain resize.")
        self.info.setText("\n".join(lines))

    # ---------------------------------------------------------------- export
    def has_image(self) -> bool:
        return self.src is not None

    def render_full(self, on_done, on_fail):
        """Full-size render with the AI result (waits for nothing: uses what is ready)."""
        base, is_ai = self._base()
        if self._needs_ai() and not is_ai:
            on_fail("The AI upscale is still running. Try again in a moment.")
            return
        p = self.p.copy()
        workers.run(lambda: pl.render(pl.prepare(base, p), p, p.width, p.height), on_done, on_fail,
                    pool=self.pools["full"])

    def format(self) -> str:
        return self.fmt.currentText()

    # ---------------------------------------------------------------- settings
    def _restore(self):
        s = self.settings
        for combo, key in ((self.size, "size"), (self.fmt, "fmt")):
            i = combo.findText(s.value(key, "")) if s.value(key) else -1
            if i >= 0:
                combo.setCurrentIndex(i)
        if self.size.currentIndex() < 0 or not s.value("size"):
            # Default: the biggest connected screen, else 4K.
            self.size.setCurrentIndex(0 if self.displays else self.size.findData("3840x2160"))
        self.cw.setValue(int(s.value("cw", 3840)))
        self.ch.setValue(int(s.value("ch", 2160)))
        (self.fit if s.value("mode") == "fit" else self.cover).setChecked(True)

    def _save_settings(self):
        if self._restoring:
            return
        s = self.settings
        s.setValue("size", self.size.currentText())
        s.setValue("fmt", self.fmt.currentText())
        s.setValue("cw", self.cw.value())
        s.setValue("ch", self.ch.value())
        s.setValue("mode", self.p.mode)
