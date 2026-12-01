"""Real-ESRGAN weights: download, safe .pth parsing, and ONNX graph building.

The official weights are PyTorch `.pth` files. Instead of shipping PyTorch (~500 MB),
we read the zip/pickle ourselves with a restricted unpickler (no arbitrary code runs)
and rebuild the small SRVGGNetCompact network as an ONNX graph for ONNX Runtime.
"""
from __future__ import annotations

import hashlib
import io
import pickle
import urllib.request
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from . import paths

_BASE = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/"


@dataclass(frozen=True)
class Weights:
    file: str
    sha256: str

    @property
    def url(self) -> str:
        return _BASE + self.file


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    weights: Weights
    # Optional "weak denoise" twin: the denoise slider interpolates between the two
    # weight sets, the same DNI trick the official Real-ESRGAN inference script uses.
    weak: Weights | None = None
    tip: str = ""  # shown on hover in the model picker


GENERAL = Weights("realesr-general-x4v3.pth", "8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292")
GENERAL_WDN = Weights("realesr-general-wdn-x4v3.pth", "1641f8c4464b9f097c9fdda5589273713f67cf59f3d909e0bd688f0cee269dca")
ANIME = Weights("realesr-animevideov3.pth", "b8a8376811077954d82ca3fcf476f1ac3da3e8a68a4f4d71363008000a18b75d")

MODELS: dict[str, Model] = {
    "photo": Model("photo", "Photo / general", GENERAL, weak=GENERAL_WDN,
                   tip="Best for photos and most images, including blurry or heavily compressed ones."),
    # Trained on anime frames: it redraws every edge as a dark ink line, which ruins photos
    # and soft paintings, so the label and tooltip say so.
    "art": Model("art", "Anime / line art", ANIME,
                 tip="Only for drawings with clean ink lines. It adds dark outlines to every edge."),
}


# ---------------------------------------------------------------- download

def ensure(w: Weights, progress=None) -> Path:
    """Return the local path of `w`, downloading it once and checking SHA-256."""
    dest = paths.models_dir() / w.file
    if dest.exists() and _sha256(dest) == w.sha256:
        return dest
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(w.url, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 16):
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    if _sha256(tmp) != w.sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {w.file}; download refused.")
    tmp.replace(dest)
    return dest


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- .pth reader

_DTYPES = {"FloatStorage": np.float32, "HalfStorage": np.float16}


def _rebuild_tensor(storage, offset, size, stride, *_):
    item = storage.itemsize
    return np.lib.stride_tricks.as_strided(
        storage[offset:], shape=size, strides=[s * item for s in stride]).astype(np.float32)


class _SafeUnpickler(pickle.Unpickler):
    """Only allows the handful of globals a plain state_dict needs."""

    def __init__(self, data: bytes, zf: zipfile.ZipFile, prefix: str):
        super().__init__(io.BytesIO(data))
        self.zf, self.prefix = zf, prefix

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return OrderedDict
        if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
            return _rebuild_tensor
        if module == "torch" and name in _DTYPES:
            return name  # storage type marker, resolved in persistent_load
        raise pickle.UnpicklingError(f"Blocked global {module}.{name}")

    def persistent_load(self, pid):
        _, stype, key, _location, _numel = pid
        raw = self.zf.read(f"{self.prefix}data/{key}")
        return np.frombuffer(raw, dtype=_DTYPES[stype])


def load_state_dict(path: Path) -> dict[str, np.ndarray]:
    with zipfile.ZipFile(path) as zf:
        pkl = next(n for n in zf.namelist() if n.endswith("data.pkl"))
        prefix = pkl[: -len("data.pkl")]
        obj = _SafeUnpickler(zf.read(pkl), zf, prefix).load()
    # Real-ESRGAN checkpoints wrap the weights in "params_ema" or "params".
    for k in ("params_ema", "params"):
        if isinstance(obj, dict) and k in obj:
            return dict(obj[k])
    return dict(obj)


# ---------------------------------------------------------------- ONNX graph

def build_onnx(sd: dict[str, np.ndarray], tile: int) -> tuple[bytes, int]:
    """SRVGGNetCompact as ONNX: conv/PReLU body, pixel shuffle, + nearest-upsampled input.

    Input is fixed to [1, 3, tile, tile] because CoreML runs fixed shapes much faster.
    Returns (model bytes, scale).
    """
    idx = sorted({int(k.split(".")[1]) for k in sd if k.startswith("body.")})
    inits, nodes, x = [], [], "input"
    for i in idx:
        w = sd[f"body.{i}.weight"]
        out = f"t{i}"
        if w.ndim == 4:  # conv 3x3, stride 1, pad 1
            inits += [numpy_helper.from_array(w, f"w{i}"), numpy_helper.from_array(sd[f"body.{i}.bias"], f"b{i}")]
            nodes.append(helper.make_node("Conv", [x, f"w{i}", f"b{i}"], [out], kernel_shape=[3, 3], pads=[1, 1, 1, 1]))
            last_out_ch = w.shape[0]
        else:  # PReLU, one slope per channel
            inits.append(numpy_helper.from_array(w.reshape(-1, 1, 1), f"a{i}"))
            nodes.append(helper.make_node("PRelu", [x, f"a{i}"], [out]))
        x = out
    scale = int(round((last_out_ch / 3) ** 0.5))
    inits.append(numpy_helper.from_array(np.array([1, 1, scale, scale], np.float32), "scales"))
    nodes += [
        helper.make_node("DepthToSpace", [x], ["up"], blocksize=scale, mode="CRD"),  # == PixelShuffle
        # PyTorch's F.interpolate(mode="nearest") == floor + asymmetric.
        helper.make_node("Resize", ["input", "", "scales"], ["base"], mode="nearest",
                         coordinate_transformation_mode="asymmetric", nearest_mode="floor"),
        helper.make_node("Add", ["up", "base"], ["output"]),
    ]
    s = tile * scale
    graph = helper.make_graph(
        nodes, "srvgg",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, [1, 3, tile, tile])],
        [helper.make_tensor_value_info("output", TensorProto.FLOAT, [1, 3, s, s])],
        inits)
    m = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    m.ir_version = 8
    onnx.checker.check_model(m)
    return m.SerializeToString(), scale


def blended_state(model: Model, denoise: float, progress=None) -> dict[str, np.ndarray]:
    """Weights for `model`; for models with a weak twin, mix by denoise strength (0..1)."""
    strong = load_state_dict(ensure(model.weights, progress))
    if model.weak is None or denoise >= 1.0:
        return strong
    weak = load_state_dict(ensure(model.weak, progress))
    return {k: denoise * strong[k] + (1.0 - denoise) * weak[k] for k in strong}
