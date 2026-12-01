"""Library page: thumbnail grid of saved wallpapers, favourites, set as wallpaper."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from ..library import Library
from . import workers

THUMB = QSize(256, 144)


def _thumb(path: str) -> tuple[str, object, QSize]:
    """Runs in a worker: QImageReader decodes at reduced size, so 4K PNGs stay fast."""
    r = QImageReader(path)
    r.setAutoTransform(True)
    full = r.size()
    if full.isValid():
        r.setScaledSize(full.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio))
    return path, r.read(), full


class LibraryView(QWidget):
    editRequested = Signal(Path)
    setWallpaper = Signal(Path, object)  # path, Display | None
    previewRequested = Signal(Path, object)

    def __init__(self, lib: Library, displays, parent=None):
        super().__init__(parent)
        self.lib, self.displays = lib, displays
        self.favs_only = False

        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setIconSize(THUMB)
        self.grid.setGridSize(QSize(THUMB.width() + 24, THUMB.height() + 48))
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.grid.itemDoubleClicked.connect(lambda it: self.editRequested.emit(Path(it.data(Qt.ItemDataRole.UserRole))))

        self.all_btn, self.fav_btn = QPushButton("All"), QPushButton("★ Favorites")
        for b in (self.all_btn, self.fav_btn):
            b.setCheckable(True)
        self.all_btn.setChecked(True)
        self.all_btn.clicked.connect(lambda: self._filter(False))
        self.fav_btn.clicked.connect(lambda: self._filter(True))
        self.set_btn = QPushButton("Set as wallpaper ▾")
        self.set_btn.clicked.connect(lambda: self._set_menu().exec(self.set_btn.mapToGlobal(self.set_btn.rect().bottomLeft())))
        open_btn = QPushButton("Open folder")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.lib.root))))
        self.count = QLabel()

        bar = QHBoxLayout()
        bar.addWidget(self.all_btn)
        bar.addWidget(self.fav_btn)
        bar.addSpacing(12)
        bar.addWidget(self.count)
        bar.addStretch()
        bar.addWidget(open_btn)
        bar.addWidget(self.set_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(self.grid)

        # Refresh when files change in Finder/Explorer too (debounced).
        self._watch = QFileSystemWatcher([str(lib.root)], self)
        self._refresh_timer = QTimer(self, singleShot=True, interval=300, timeout=self.refresh)
        self._watch.directoryChanged.connect(lambda _: self._refresh_timer.start())
        self.refresh()

    # ---------------------------------------------------------------- list
    def refresh(self):
        self.grid.clear()
        items = self.lib.items(self.favs_only)
        self.count.setText(f"{len(items)} wallpaper{'s' * (len(items) != 1)} · {self.lib.root}")
        placeholder = QPixmap(THUMB)
        placeholder.fill(Qt.GlobalColor.darkGray)
        self._rows: dict[str, QListWidgetItem] = {}
        for p in items:
            it = QListWidgetItem(QIcon(placeholder), self._label(p))
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            it.setToolTip(p.name)
            self.grid.addItem(it)
            self._rows[str(p)] = it
            workers.run(lambda s=str(p): _thumb(s), self._thumb_ready)

    def _label(self, p: Path, size: QSize | None = None) -> str:
        star = "★ " if self.lib.is_favorite(p) else ""
        dims = f"{size.width()}×{size.height()}" if size and size.isValid() else ""
        return f"{star}{dims}"

    def _thumb_ready(self, res):
        path, img, full = res
        it = self._rows.get(path)
        if it is None or img.isNull():
            return
        it.setIcon(QIcon(QPixmap.fromImage(img)))
        it.setText(self._label(Path(path), full))

    def _filter(self, favs: bool):
        self.favs_only = favs
        self.all_btn.setChecked(not favs)
        self.fav_btn.setChecked(favs)
        self.refresh()

    def selected(self) -> list[Path]:
        return [Path(it.data(Qt.ItemDataRole.UserRole)) for it in self.grid.selectedItems()]

    # ---------------------------------------------------------------- actions
    def _set_menu(self, signal=None) -> QMenu:
        """Display picker that emits `signal` (default: setWallpaper) with the selected file."""
        signal = signal or self.setWallpaper
        m = QMenu(self)
        sel = self.selected()
        if not sel:
            m.addAction("Select a wallpaper first").setEnabled(False)
            return m
        p = sel[0]
        m.addAction("All displays", lambda: signal.emit(p, None))
        for d in self.displays:
            m.addAction(f"{d.name} ({d.width}×{d.height})", lambda d=d: signal.emit(p, d))
        return m

    def _menu(self, pos):
        sel = self.selected()
        if not sel:
            return
        m = QMenu(self)
        for title, sig in (("Preview on desktop", self.previewRequested), ("Set as wallpaper", self.setWallpaper)):
            sub = self._set_menu(sig)
            sub.setTitle(title)
            m.addMenu(sub)
        m.addAction("Edit", lambda: self.editRequested.emit(sel[0]))
        m.addAction("Toggle favorite", lambda: self._toggle_fav(sel))
        m.addAction("Show in folder", lambda: _reveal(sel[0]))
        m.addSeparator()
        m.addAction("Move to Trash…", lambda: self._trash(sel))
        m.exec(self.grid.mapToGlobal(pos))

    def _toggle_fav(self, paths):
        for p in paths:
            self.lib.toggle_favorite(p)
        self.refresh()

    def _trash(self, paths):
        names = "\n".join(p.name for p in paths[:8]) + ("\n…" if len(paths) > 8 else "")
        if QMessageBox.question(self, "Move to Trash",
                                f"Move {len(paths)} file(s) to the Trash? You can restore them from there.\n\n{names}") \
                != QMessageBox.StandardButton.Yes:
            return
        for p in paths:
            self.lib.trash(p)
        self.refresh()


def _reveal(p: Path):
    import subprocess
    import sys
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(p)], check=False)
    elif sys.platform == "win32":
        subprocess.run(["explorer", "/select,", str(p)], check=False)
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.parent)))
