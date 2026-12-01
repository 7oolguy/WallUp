"""Wallpaper geometry (cover/fit), colour adjustments and rendering.

Everything works in normalised crop boxes, so the same edit applies to the original
(for the "before" view) and to the 4x AI result (for the "after" view and export).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

PRESETS: list[tuple[str, int, int]] = [
    ("4K UHD", 3840, 2160),
    ("5K", 5120, 2880),
    ("1440p QHD", 2560, 1440),
    ("1080p FHD", 1920, 1080),
    ("Ultrawide 1440p", 3440, 1440),
    ("Ultrawide 4K", 5120, 2160),
    ("Phone (1290×2796)", 1290, 2796),
]

MAX_AI_PIXELS = 140_000_000  # cap for the 4x result (~420 MB as uint8 RGB)


@dataclass
class Params:
    width: int = 3840
    height: int = 2160
    mode: str = "cover"            # "cover" crops to fill, "fit" letterboxes on a blurred fill
    focus: tuple[float, float] = (0.5, 0.5)  # crop centre, normalised
    zoom: float = 1.0              # extra crop zoom in cover mode
    rotate: int = 0                # quarter turns counter-clockwise
    flip_h: bool = False
    flip_v: bool = False
    exposure: float = 0.0          # EV stops, -2..2
    contrast: float = 0.0          # -1..1
    saturation: float = 0.0        # -1..1
    warmth: float = 0.0            # -1..1
    sharpen: float = 0.3           # 0..1, applied after the final resize
    # Free crop, normalised (x0, y0, x1, y1) on the *unrotated* source, so rotating or
    # flipping later never moves it. The source itself is never modified.
    crop: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    extra: dict = field(default_factory=dict)

    def copy(self, **kw) -> "Params":
        return replace(self, **kw)


def orient(img: np.ndarray, p: Params) -> np.ndarray:
    """Rotate/flip as cheap numpy views (no copy until needed)."""
    if p.rotate % 4:
        img = np.rot90(img, p.rotate % 4)
    if p.flip_h:
        img = img[:, ::-1]
    if p.flip_v:
        img = img[::-1]
    return img


def map_box(box, p: Params, inverse: bool = False) -> tuple[float, float, float, float]:
    """Normalised box from source to oriented (rotated/flipped) space, or back with inverse."""
    pts = []
    for x, y in ((box[0], box[1]), (box[2], box[3])):
        if inverse:
            if p.flip_v:
                y = 1 - y
            if p.flip_h:
                x = 1 - x
            for _ in range(p.rotate % 4):
                x, y = 1 - y, x
        else:
            for _ in range(p.rotate % 4):  # np.rot90 (counter-clockwise): (x, y) -> (y, 1 - x)
                x, y = y, 1 - x
            if p.flip_h:
                x = 1 - x
            if p.flip_v:
                y = 1 - y
        pts.append((x, y))
    (ax, ay), (bx, by) = pts
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


def crop_view(oriented: np.ndarray, p: Params) -> np.ndarray:
    """Apply the free crop to an already oriented image (a numpy view, no copy)."""
    if tuple(p.crop) == (0.0, 0.0, 1.0, 1.0):
        return oriented
    h, w = oriented.shape[:2]
    x0, y0, x1, y1 = map_box(p.crop, p)
    c0, r0 = int(round(x0 * w)), int(round(y0 * h))
    return oriented[r0:max(r0 + 1, int(round(y1 * h))), c0:max(c0 + 1, int(round(x1 * w)))]


def prepare(img: np.ndarray, p: Params) -> np.ndarray:
    """Source to what framing works on: oriented, then cropped."""
    return crop_view(orient(img, p), p)


def crop_box(w: int, h: int, p: Params) -> tuple[float, float, float, float]:
    """Normalised (x0, y0, x1, y1) of the source region that becomes the wallpaper."""
    if p.mode == "fit":
        return 0.0, 0.0, 1.0, 1.0
    target_ar, src_ar = p.width / p.height, w / h
    bw, bh = (target_ar / src_ar, 1.0) if src_ar > target_ar else (1.0, src_ar / target_ar)
    bw, bh = bw / p.zoom, bh / p.zoom
    cx = min(max(p.focus[0], bw / 2), 1 - bw / 2)
    cy = min(max(p.focus[1], bh / 2), 1 - bh / 2)
    return cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2


def clamp_focus(w: int, h: int, p: Params) -> tuple[float, float]:
    x0, y0, x1, y1 = crop_box(w, h, p)
    return (x0 + x1) / 2, (y0 + y1) / 2


def needed_scale(w: int, h: int, p: Params) -> float:
    """How much the source must be enlarged to fill the target (drives the AI decision)."""
    x0, y0, x1, y1 = crop_box(w, h, p)
    cw, ch = (x1 - x0) * w, (y1 - y0) * h
    if p.mode == "fit":
        return min(p.width / cw, p.height / ch)
    return max(p.width / cw, p.height / ch)


def preclean(img: np.ndarray) -> np.ndarray:
    """Tame heavy JPEG damage before the AI, which would otherwise sharpen it into fake detail.

    A 3x3 median on brightness removes the ringing specks around strong edges (a bright sun
    behind a dark ridge) while keeping the edge itself; a light blur on colour smooths the
    blocky half-resolution chroma. Costs a little fine texture, so it only runs when asked.
    """
    y, cb, cr = Image.fromarray(img).convert("YCbCr").split()
    y = y.filter(ImageFilter.MedianFilter(3))
    cb, cr = (c.filter(ImageFilter.GaussianBlur(1.5)) for c in (cb, cr))
    return np.asarray(Image.merge("YCbCr", (y, cb, cr)).convert("RGB"))


def ai_input(img: np.ndarray, scale: int = 4) -> np.ndarray:
    """Shrink very large sources so the AI result stays under MAX_AI_PIXELS."""
    h, w = img.shape[:2]
    if h * w * scale * scale <= MAX_AI_PIXELS:
        return img
    f = (MAX_AI_PIXELS / (h * w * scale * scale)) ** 0.5
    return np.asarray(Image.fromarray(img).resize((int(w * f), int(h * f)), Image.LANCZOS))


def render(base: np.ndarray, p: Params, out_w: int, out_h: int, *, sharpen: bool = True,
           fast: bool = False) -> np.ndarray:
    """Render `base` (already oriented and cropped, see prepare) into an out_w x out_h wallpaper.

    fast=True (live preview drafts) uses bilinear instead of Lanczos: ~5x quicker, same framing.
    """
    h, w = base.shape[:2]
    resample = Image.BILINEAR if fast else Image.LANCZOS
    pil = Image.fromarray(np.ascontiguousarray(base))
    if p.mode == "fit":
        s = min(out_w / w, out_h / h)
        fw, fh = max(1, round(w * s)), max(1, round(h * s))
        fg = pil.resize((fw, fh), resample)
        # Blurred, slightly darkened cover crop fills the bars.
        bx = crop_box(w, h, p.copy(mode="cover", width=out_w, height=out_h, zoom=1.0, focus=(0.5, 0.5)))
        bg = pil.crop(_px(bx, w, h)).resize((max(1, out_w // 8), max(1, out_h // 8)), Image.BILINEAR)
        bg = bg.filter(ImageFilter.GaussianBlur(max(2, out_w // 300))).resize((out_w, out_h), Image.BILINEAR)
        bg = Image.eval(bg, lambda v: int(v * 0.75))
        bg.paste(fg, ((out_w - fw) // 2, (out_h - fh) // 2))
        img = bg
    else:
        img = pil.resize((out_w, out_h), resample, box=_pxf(crop_box(w, h, p), w, h))
    arr = adjust(np.asarray(img), p)
    if sharpen and p.sharpen > 0:
        # Radius follows output size so the preview and the 4K export look alike.
        r = max(0.6, 1.2 * out_w / 3840)
        arr = np.asarray(Image.fromarray(arr).filter(
            ImageFilter.UnsharpMask(radius=r, percent=int(160 * p.sharpen), threshold=2)))
    return arr


def adjust(arr: np.ndarray, p: Params) -> np.ndarray:
    """Exposure, warmth and contrast are per-channel curves, so they run as one 256-entry
    lookup table per channel (C speed, ~10x faster than float math). Saturation then blends
    with greyscale, which is what ImageEnhance.Color does."""
    if not any((p.exposure, p.contrast, p.saturation, p.warmth)):
        return arr
    x = np.arange(256, dtype=np.float32) / 255.0
    luts = []
    for gain in (1 + 0.12 * p.warmth, 1.0, 1 - 0.12 * p.warmth):  # R, G, B
        c = x * (2.0 ** p.exposure) * gain
        c = (c - 0.5) * (1 + p.contrast) + 0.5
        luts.append((np.clip(c, 0, 1) * 255 + 0.5).astype(np.uint8))
    im = Image.fromarray(arr).point(np.concatenate(luts).tolist())
    if p.saturation:
        im = ImageEnhance.Color(im).enhance(1 + p.saturation)
    return np.asarray(im)


def save(arr: np.ndarray, path, fmt: str = "PNG") -> None:
    """Writes to a hidden temp file, then renames: the library's folder watcher never sees
    a half-written image (that showed up as broken thumbnails)."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.part")
    im = Image.fromarray(arr)
    if fmt.upper() in ("JPG", "JPEG"):
        im.save(tmp, "JPEG", quality=95, subsampling=0, optimize=True)
    else:
        im.save(tmp, "PNG", optimize=False, compress_level=6)
    os.replace(tmp, path)


def _pxf(box, w, h):
    return box[0] * w, box[1] * h, box[2] * w, box[3] * h


def _px(box, w, h):
    return tuple(int(round(v)) for v in _pxf(box, w, h))
