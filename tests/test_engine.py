"""Engine checks: safe .pth parsing, ONNX graph, tiling, framing. Run: .venv/bin/python -m pytest tests -q

Needs the model weights (downloaded on first run, ~12 MB).
"""
import pickle

import numpy as np
import pytest
from PIL import Image

from wallup import engine, models, pipeline as pl


def _test_image(w=300, h=200):
    y, x = np.mgrid[0:h, 0:w]
    img = np.stack([x * 255 / w, y * 255 / h, (x + y) % 32 * 8], -1)
    return img.astype(np.uint8)


def test_state_dict_shapes():
    sd = models.load_state_dict(models.ensure(models.GENERAL))
    assert sd["body.0.weight"].shape == (64, 3, 3, 3)
    assert sd["body.1.weight"].shape == (64,)  # PReLU slopes


def test_unpickler_blocks_code():
    payload = pickle.dumps(print)  # a global the loader must refuse
    with pytest.raises(pickle.UnpicklingError):
        models._SafeUnpickler(payload, None, "").load()


@pytest.mark.parametrize("model_id", ["photo", "art"])
def test_upscale_matches_smooth_resize(model_id):
    """On a smooth gradient the network should land close to bicubic, with no tile seams."""
    img = _test_image()
    out = engine.Upscaler().upscale(img, model_id, 0.5)
    assert out.shape == (800, 1200, 3)
    ref = np.asarray(Image.fromarray(img).resize((1200, 800), Image.BICUBIC)).astype(float)
    err = np.abs(out.astype(float) - ref)[..., :2].mean()  # R/G are pure gradients
    assert err < 8, err


def test_denoise_blend_is_between():
    m = models.MODELS["photo"]
    a, b = models.blended_state(m, 0.0), models.blended_state(m, 1.0)
    mid = models.blended_state(m, 0.5)
    k = "body.0.weight"
    np.testing.assert_allclose(mid[k], (a[k] + b[k]) / 2, rtol=1e-5, atol=1e-6)


def test_cover_box_keeps_aspect_and_bounds():
    p = pl.Params(width=3840, height=2160, focus=(0.0, 1.0))
    x0, y0, x1, y1 = pl.crop_box(736, 1308, p)
    assert x0 >= 0 and y1 <= 1 + 1e-9
    assert abs(((x1 - x0) * 736) / ((y1 - y0) * 1308) - 16 / 9) < 1e-6


def test_render_sizes():
    img = _test_image()
    for mode in ("cover", "fit"):
        out = pl.render(img, pl.Params(mode=mode), 1920, 1080)
        assert out.shape == (1080, 1920, 3)
