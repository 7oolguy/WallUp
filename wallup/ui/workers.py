"""Tiny thread-pool helper: run a function off the UI thread, get results back on the UI thread."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class _Relay(QObject):
    """Created on the UI thread. Its own slots receive the worker's signals, so Qt queues
    them onto the UI thread (a bare lambda would run in the worker thread instead)."""

    done = Signal(object)
    failed = Signal(str)
    progress = Signal(float)

    def __init__(self, on_done, on_fail, on_progress):
        super().__init__()
        self.cbs = (on_done, on_fail, on_progress)
        self.done.connect(self._done)
        self.failed.connect(self._failed)
        self.progress.connect(self._progress)

    @Slot(object)
    def _done(self, r):
        _live.discard(self)
        if self.cbs[0]:
            self.cbs[0](r)

    @Slot(str)
    def _failed(self, m):
        _live.discard(self)
        if self.cbs[1]:
            self.cbs[1](m)

    @Slot(float)
    def _progress(self, v):
        if self.cbs[2]:
            self.cbs[2](v)


class _Job(QRunnable):
    def __init__(self, fn, relay: _Relay):
        super().__init__()
        self.fn, self.relay = fn, relay

    def run(self):
        try:
            res = self.fn(self.relay.progress.emit) if self.relay.cbs[2] else self.fn()
        except Exception as e:  # noqa: BLE001 - surfaced to the UI
            traceback.print_exc()
            self._emit(self.relay.failed, str(e) or type(e).__name__)
            return
        self._emit(self.relay.done, res)

    @staticmethod
    def _emit(signal, value):
        try:
            signal.emit(value)
        except RuntimeError:
            pass  # app is quitting and the relay is gone; nobody is waiting for the result


_live: set[_Relay] = set()  # keep relays alive until the job reports back


def run(fn, on_done=None, on_fail=None, on_progress=None, pool: QThreadPool | None = None):
    """fn() or fn(progress) when on_progress is given."""
    relay = _Relay(on_done, on_fail, on_progress)
    _live.add(relay)
    (pool or QThreadPool.globalInstance()).start(_Job(fn, relay))
