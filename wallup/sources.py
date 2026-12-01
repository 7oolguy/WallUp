"""Loading images from files, raw bytes or URLs (with a Pinterest full-size shortcut)."""
from __future__ import annotations

import io
import re
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MAX_DOWNLOAD = 60 * 1024 * 1024
_UA = "Mozilla/5.0 (Macintosh) WallUp/0.1"

# Pinterest serves resized copies like i.pinimg.com/736x/ab/cd/ef.jpg; the same path
# under /originals/ is the largest file the uploader gave. Always try that first.
_PIN = re.compile(r"^(https?://i\.pinimg\.com/)[^/]+(/.+)$")


# libjpeg's quality-50 luminance table; files scale it by quality, so comparing against it
# recovers roughly the quality the file was saved with.
_STD_LUMA_SUM = sum((16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55,
                     14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
                     18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
                     49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99))


def from_path(p: str | Path) -> tuple[np.ndarray, int | None]:
    """(RGB pixels, estimated JPEG quality or None)."""
    with Image.open(p) as im:
        return to_rgb(im), jpeg_quality(im)


def from_bytes(data: bytes) -> tuple[np.ndarray, int | None]:
    with Image.open(io.BytesIO(data)) as im:
        return to_rgb(im), jpeg_quality(im)


def jpeg_quality(im: Image.Image) -> int | None:
    """Estimated save quality (1-100) of a JPEG from its luminance table; None if not a JPEG."""
    q = getattr(im, "quantization", None)
    if im.format != "JPEG" or not q or len(q.get(0, ())) != 64:
        return None
    scale = sum(q[0]) * 100 / _STD_LUMA_SUM  # inverse of libjpeg's quality -> scale mapping
    return max(1, min(100, round(5000 / scale if scale > 100 else (200 - scale) / 2)))


def start_clean(quality: int | None) -> bool:
    """Whether a new image starts with the JPEG clean-up on (see pipeline.preclean)."""
    return quality is not None and quality < 60


def start_denoise(quality: int | None) -> float:
    """Denoise to start a new image at: heavy JPEG damage needs the full clean-up."""
    if quality is None:
        return 0.5
    return 1.0 if quality < 60 else 0.75 if quality < 80 else 0.5


def to_rgb(im: Image.Image) -> np.ndarray:
    im = ImageOps.exif_transpose(im)  # phones store rotation in EXIF
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (0, 0, 0, 255))
        im = Image.alpha_composite(bg, im)
    return np.asarray(im.convert("RGB"))


def candidates(url: str) -> list[str]:
    m = _PIN.match(url)
    return [f"{m.group(1)}originals{m.group(2)}", url] if m and "/originals/" not in url else [url]


def from_url(url: str) -> tuple[np.ndarray, int | None, str]:
    """Returns (image, JPEG quality or None, url actually used). Tries the Pinterest original first."""
    last = None
    for u in candidates(url):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                if not r.headers.get("Content-Type", "").startswith("image/"):
                    raise ValueError("The link is not an image.")
                data = r.read(MAX_DOWNLOAD + 1)
            if len(data) > MAX_DOWNLOAD:
                raise ValueError("Image is larger than 60 MB.")
            return *from_bytes(data), u
        except Exception as e:  # noqa: BLE001 - fall through to the next candidate
            last = e
    raise RuntimeError(f"Could not load image: {last}")


def stem_for(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", Path(name.split("?")[0]).stem).strip("_")
    return (s or "wallpaper")[:60]
