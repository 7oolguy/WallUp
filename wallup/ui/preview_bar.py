"""Floating Keep / Revert bar shown while a wallpaper is being previewed on the real desktop."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget


class PreviewBar(QWidget):
    keep = Signal()
    revert = Signal()

    def __init__(self, text: str):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.FramelessWindowHint)
        # Tool windows hide when the app is in the background on macOS; this one must stay.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        box = QFrame(self)
        box.setObjectName("box")
        box.setStyleSheet("#box { background: rgba(20,20,24,235); border-radius: 12px; }"
                          "QLabel { color: #eee; font-size: 13px; }"
                          "QPushButton { padding: 6px 16px; border-radius: 7px; color: #eee;"
                          " background: rgba(255,255,255,30); border: none; }"
                          "QPushButton#keep { background: #2f7cf6; color: white; }")
        label = QLabel(text)
        keep, revert = QPushButton("Keep"), QPushButton("Revert")
        keep.setObjectName("keep")
        keep.clicked.connect(self.keep)
        revert.clicked.connect(self.revert)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(16, 10, 10, 10)
        lay.setSpacing(10)
        lay.addWidget(label)
        lay.addSpacing(8)
        lay.addWidget(revert)
        lay.addWidget(keep)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self.revert.emit)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=self.keep.emit)

    def show_centered(self):
        """Top centre of the main screen, just under the menu bar."""
        self.adjustSize()
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.center().x() - self.width() // 2, g.top() + 16)
        self.show()
        self.raise_()
