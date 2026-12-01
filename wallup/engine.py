"""Tiled AI upscaling with ONNX Runtime (CoreML on macOS, DirectML on Windows, CPU fallback)."""
from __future__ import annotations

import sys
import threading

import numpy as np
import onnxruntime as ort

from . import models

TILE = 256  # input tile incl. overlap; fixed shape keeps CoreML on the fast path
PAD = 16    # overlap on each side, cropped away to hide tile seams


def _providers() -> list:
    avail = ort.get_available_providers()
    if sys.platform == "darwin" and "CoreMLExecutionProvider" in avail:
        return [("CoreMLExecutionProvider", {"ModelFormat": "MLProgram", "MLComputeUnits": "ALL"}),
                "CPUExecutionProvider"]
    if "DmlExecutionProvider" in avail:
        return ["DmlExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


class Cancelled(Exception):
    pass


class Upscaler:
    """Caches one ONNX session per (model, denoise step); building one takes a moment."""

    def __init__(self):
        self._sessions: dict[tuple[str, float], tuple[ort.InferenceSession, int]] = {}
        self._lock = threading.Lock()

    def session(self, model_id: str, denoise: float, progress=None):
        model = models.MODELS[model_id]
        # Round to 0.1 so dragging the slider doesn't build dozens of sessions.
        key = (model_id, round(denoise, 1) if model.weak else 1.0)
        with self._lock:
            if key not in self._sessions:
                sd = models.blended_state(model, key[1], progress)
                blob, scale = models.build_onnx(sd, TILE)
                opts = ort.SessionOptions()
                opts.log_severity_level = 3
                self._sessions[key] = (ort.InferenceSession(blob, opts, providers=_providers()), scale)
            return self._sessions[key]

    def upscale(self, img: np.ndarray, model_id: str, denoise: float = 0.5,
                progress=None, cancel=None) -> np.ndarray:
        """img: HxWx3 uint8 RGB. Returns (H*s)x(W*s)x3 uint8."""
        sess, s = self.session(model_id, denoise)
        h, w = img.shape[:2]
        core = TILE - 2 * PAD
        ny, nx = -(-h // core), -(-w // core)
        # Pad PAD on every side plus enough bottom/right to fill whole tiles.
        pads = ((PAD, PAD + ny * core - h), (PAD, PAD + nx * core - w), (0, 0))
        mode = "reflect" if min(h, w) > PAD + core else "edge"  # reflect needs pad < size
        src = np.pad(img.astype(np.float32) / 255.0, pads, mode=mode)
        out = np.empty((ny * core * s, nx * core * s, 3), np.float32)
        total, done = ny * nx, 0
        for ty in range(ny):
            for tx in range(nx):
                if cancel and cancel():
                    raise Cancelled
                y, x = ty * core, tx * core
                tile = src[y:y + TILE, x:x + TILE].transpose(2, 0, 1)[None]
                res = sess.run(None, {"input": np.ascontiguousarray(tile)})[0][0]
                out[y * s:(y + core) * s, x * s:(x + core) * s] = \
                    res[:, PAD * s:(PAD + core) * s, PAD * s:(PAD + core) * s].transpose(1, 2, 0)
                done += 1
                if progress:
                    progress(done / total)
        out = out[:h * s, :w * s]
        return (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
