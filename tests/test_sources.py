"""JPEG quality estimate and the denoise it picks for a new image."""
import io

import numpy as np
import pytest
from PIL import Image

from wallup import sources


def _jpeg(q: int) -> bytes:
    rng = np.random.default_rng(0)
    buf = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (64, 64, 3), np.uint8)).save(buf, "JPEG", quality=q)
    return buf.getvalue()


# Below ~15 libjpeg clips table entries at 255, so only the bucket (heavy damage) is reliable.
@pytest.mark.parametrize("q", [22, 50, 75, 90, 95])
def test_quality_roughly_recovered(q):
    _, est = sources.from_bytes(_jpeg(q))
    assert abs(est - q) <= 2


def test_png_has_no_quality():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "PNG")
    assert sources.from_bytes(buf.getvalue())[1] is None


def test_start_denoise():
    assert sources.start_denoise(None) == 0.5
    assert sources.start_denoise(22) == 1.0
    assert sources.start_denoise(70) == 0.75
    assert sources.start_denoise(90) == 0.5
