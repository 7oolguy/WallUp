"""Main window: Edit / Library tabs, opening images (file, drop, paste, link), saving."""
from __future__ import annotations

from pathlib import Path

import shutil
import time

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QInputDialog, QMainWindow, QMenu, QMessageBox, QTabWidget,
                               QToolButton)

from .. import __version__, engine, pipeline as pl, sources
from ..library import Library
from ..paths import data_dir, default_library
from ..wallpaper import Display, restore, set_wallpaper, snapshot
from . import workers
from .editor import Editor
from .library_view import LibraryView
from .preview_bar import PreviewBar

OPEN_FILTER = "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif)"


def detect_displays() -> list[Display]:
    """Connected screens in physical pixels, biggest first."""
    out = []
    for s in QGuiApplication.screens():
        g, r = s.geometry(), s.devicePixelRatio()
        out.append(Display(s.name() or "Display", round(g.width() * r), round(g.height() * r), g.x(), g.y()))
    return sorted(out, key=lambda d: d.width * d.height, reverse=True)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"WallUp {__version__}")
        self.resize(1440, 900)
        self.setAcceptDrops(True)
        self.settings = QSettings("WallUp", "WallUp")
        self.lib = Library(default_library())
        self.displays = detect_displays()

        self.editor = Editor(engine.Upscaler(), self.displays)
        self.editor.status.connect(lambda m: self.statusBar().showMessage(m, 8000))
        self.library = LibraryView(self.lib, self.displays)
        self.library.editRequested.connect(self.edit_from_library)
        self.library.setWallpaper.connect(self._set_wallpaper)
        self.library.previewRequested.connect(lambda p, d: self._start_preview(p, d, temp=False))
        self._preview: dict | None = None  # active desktop preview, see _start_preview

        self.tabs = QTabWidget()
        self.tabs.addTab(self.editor, "Edit")
        self.tabs.addTab(self.library, "Library")
        self.setCentralWidget(self.tabs)
        self._build_toolbar()
        self.statusBar().showMessage("Tip: copy an image (or a Pinterest image link) and press ⌘V / Ctrl+V.")

    # ---------------------------------------------------------------- toolbar
    def _build_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        def act(text, slot, key=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if key:
                a.setShortcut(key)
            tb.addAction(a)
            return a

        act("Open…", self.open_dialog, QKeySequence.StandardKey.Open)
        act("Paste", self.paste, QKeySequence.StandardKey.Paste)
        act("From link…", self.from_link_dialog, "Ctrl+L")
        tb.addSeparator()
        act("Save to library", self.save_to_library, QKeySequence.StandardKey.Save)
        act("Export…", self.export_dialog, "Ctrl+Shift+S")
        tb.addSeparator()
        for text, slot in (("Preview on desktop", self.preview_from_editor), ("Set as wallpaper", self._save_and_set)):
            btn = QToolButton()
            btn.setText(text)
            btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            m = QMenu(btn)
            m.addAction("All displays", lambda s=slot: s(None))
            for d in self.displays:
                m.addAction(f"{d.name} ({d.width}×{d.height})", lambda s=slot, d=d: s(d))
            btn.setMenu(m)
            tb.addWidget(btn)

    # ---------------------------------------------------------------- open
    def open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open image", str(Path.home() / "Downloads"), OPEN_FILTER)
        if f:
            self.open_path(Path(f))

    def open_path(self, p: Path):
        self._load(lambda: (*sources.from_path(p), p.name))

    def edit_from_library(self, p: Path):
        """Re-open a saved wallpaper from its original with the same edit, so a new crop or
        framing starts from full quality; falls back to the file itself."""
        hit = self.lib.edit_for(p)
        if hit is None:
            self.open_path(p)
            return
        orig, rec = hit
        self._load(lambda: (*sources.from_path(orig), rec.get("name", p.stem)), record=rec)

    def from_link_dialog(self):
        url, ok = QInputDialog.getText(self, "Open image link",
                                       "Image URL (Pinterest links load the full-size original when available):")
        if ok and url.strip():
            self.open_url(url.strip())

    def open_url(self, url: str):
        self.statusBar().showMessage("Downloading…")

        self._load(lambda: sources.from_url(url), note_url=True)

    def paste(self):
        cb = QGuiApplication.clipboard()
        md = cb.mimeData()
        if md.hasImage():
            img = cb.image().convertToFormat(cb.image().Format.Format_RGB888)
            self._load(lambda: (_qimage_to_np(img), None, "pasted"))
        elif md.hasUrls() and md.urls()[0].isLocalFile():
            self.open_path(Path(md.urls()[0].toLocalFile()))
        elif md.hasText() and md.text().strip().startswith(("http://", "https://")):
            self.open_url(md.text().strip())
        else:
            self.statusBar().showMessage("Clipboard has no image or image link.", 5000)

    def _load(self, fn, note_url=False, record=None):
        """fn runs off the UI thread and returns (pixels, JPEG quality or None, name)."""
        def done(res):
            arr, quality, name = res
            self.editor.load_image(arr, sources.stem_for(name), record, quality)
            self.tabs.setCurrentWidget(self.editor)
            extra = " (Pinterest original)" if note_url and "/originals/" in name else ""
            self.statusBar().showMessage(f"Loaded {arr.shape[1]}×{arr.shape[0]}{extra}", 6000)

        workers.run(fn, done, lambda m: QMessageBox.warning(self, "Could not open image", m))

    # drag & drop: files, browser images (URL) or raw image data
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasUrls() or md.hasImage() or md.hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasUrls():
            u = md.urls()[0]
            if u.isLocalFile():
                self.open_path(Path(u.toLocalFile()))
            else:
                self.open_url(u.toString())
        elif md.hasImage():
            img = md.imageData().convertToFormat(md.imageData().Format.Format_RGB888)
            self._load(lambda: (_qimage_to_np(img), None, "dropped"))
        elif md.hasText() and md.text().startswith("http"):
            self.open_url(md.text().strip())

    # ---------------------------------------------------------------- save / set
    def _render_then(self, then):
        if not self.editor.has_image():
            self.statusBar().showMessage("Open an image first.", 4000)
            return
        self.statusBar().showMessage("Rendering full size…")
        self.editor.render_full(then, lambda m: QMessageBox.warning(self, "Cannot save yet", m))

    def save_to_library(self, then=None):
        p = self.editor.p
        ext = "jpg" if self.editor.format() == "JPEG" else "png"
        dest = self.lib.new_path(self.editor.name, p.width, p.height, ext)
        fmt = self.editor.format()
        src, rec = self.editor.src, self.editor.edit_record()  # captured now: the edit may change meanwhile

        def save(arr):
            workers.run(lambda: (pl.save(arr, dest, fmt), self.lib.keep_original(src)), saved,
                        lambda m: QMessageBox.warning(self, "Save failed", m))

        def saved(res):
            path, orig = dest, res[1]
            self.lib.record_edit(path, orig, rec)
            self.statusBar().showMessage(f"Saved {path.name}", 6000)
            self.library.refresh()
            if then:
                then(path)

        self._render_then(save)

    def export_dialog(self):
        p, fmt = self.editor.p, self.editor.format()
        ext = "jpg" if fmt == "JPEG" else "png"
        start = str(Path.home() / "Pictures" / f"{self.editor.name}_{p.width}x{p.height}.{ext}")
        f, _ = QFileDialog.getSaveFileName(self, "Export wallpaper", start, f"{fmt} (*.{ext})")
        if not f:
            return
        self._render_then(lambda arr: workers.run(
            lambda: pl.save(arr, f, fmt), lambda _: self.statusBar().showMessage(f"Exported {Path(f).name}", 6000),
            lambda m: QMessageBox.warning(self, "Export failed", m)))

    def _save_and_set(self, display):
        self.save_to_library(then=lambda path: self._set_wallpaper(path, display))

    # ---------------------------------------------------------------- desktop preview
    def preview_from_editor(self, display):
        """Render the current edit to a temp file and try it as the real wallpaper."""
        fmt = self.editor.format()
        folder = data_dir() / "preview"
        folder.mkdir(exist_ok=True)
        for old in folder.iterdir():  # leftovers from a crash or force-quit
            old.unlink(missing_ok=True)
        # Unique name each time: macOS caches wallpapers by path and would show the old one.
        tmp = folder / f"preview-{int(time.time() * 1000)}.{'jpg' if fmt == 'JPEG' else 'png'}"
        self._render_then(lambda arr: workers.run(
            lambda: (pl.save(arr, tmp, fmt), tmp)[1],
            lambda path: self._start_preview(path, display, temp=True),
            lambda m: QMessageBox.warning(self, "Preview failed", m)))

    def _start_preview(self, path: Path, display, temp: bool):
        if self._preview:
            self._end_preview(keep=False)
        try:
            snap = snapshot(display)
            set_wallpaper(path, display)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Could not preview", str(e))
            return
        where = display.name if display else "all displays"
        bar = PreviewBar(f"Previewing on {where}")
        bar.keep.connect(lambda: self._end_preview(keep=True))
        bar.revert.connect(lambda: self._end_preview(keep=False))
        self._preview = {"snap": snap, "path": Path(path), "temp": temp, "display": display, "bar": bar}
        bar.show_centered()
        self.showMinimized()  # get out of the way so the desktop is visible

    def _end_preview(self, keep: bool):
        pv, self._preview = self._preview, None
        if pv is None:
            return
        pv["bar"].close()
        try:
            if keep and pv["temp"]:
                # Move the rendered file into the library and point the wallpaper at it,
                # so nothing depends on the temp folder.
                p = self.editor.p
                dest = self.lib.new_path(self.editor.name, p.width, p.height, pv["path"].suffix[1:])
                shutil.move(pv["path"], dest)
                set_wallpaper(dest, pv["display"])
                src, rec = self.editor.src, self.editor.edit_record()
                workers.run(lambda: self.lib.keep_original(src), lambda o: self.lib.record_edit(dest, o, rec))
                self.library.refresh()
                self.statusBar().showMessage(f"Kept. Saved {dest.name} to the library.", 8000)
            elif keep:
                self.statusBar().showMessage("Kept.", 5000)
            else:
                restore(pv["snap"])
                if pv["temp"]:
                    pv["path"].unlink(missing_ok=True)
                self.statusBar().showMessage("Previous wallpaper restored.", 5000)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Preview", str(e))
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self._preview:  # never leave a temp preview behind as the wallpaper
            self._end_preview(keep=False)
        super().closeEvent(e)

    def _set_wallpaper(self, path: Path, display):
        try:
            set_wallpaper(path, display)
            where = display.name if display else "all displays"
            self.statusBar().showMessage(f"Wallpaper set on {where}.", 6000)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Could not set wallpaper", str(e))


def _qimage_to_np(img):
    import numpy as np
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return buf[:, : w * 3].reshape(h, w, 3).copy()
