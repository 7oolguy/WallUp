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


def from_path(p: str | Path) -> np.ndarray:
    with Image.open(p) as im:
        return to_rgb(im)


def from_bytes(data: bytes) -> np.ndarray:
    with Image.open(io.BytesIO(data)) as im:
        return to_rgb(im)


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


def from_url(url: str) -> tuple[np.ndarray, str]:
    """Returns (image, url actually used). Tries the Pinterest original first."""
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
            return from_bytes(data), u
        except Exception as e:  # noqa: BLE001 - fall through to the next candidate
            last = e
    raise RuntimeError(f"Could not load image: {last}")


def stem_for(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", Path(name.split("?")[0]).stem).strip("_")
    return (s or "wallpaper")[:60]
