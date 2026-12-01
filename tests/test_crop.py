"""Free crop: coordinates survive rotate/flip, crop is a view, library keeps the original."""
import itertools

import numpy as np

from wallup import pipeline as pl
from wallup.library import Library


def test_map_box_roundtrip_and_matches_pixels():
    img = np.arange(60 * 40 * 3, dtype=np.uint8).reshape(40, 60, 3)
    box = (0.1, 0.25, 0.5, 0.75)  # source space
    want = img[10:30, 6:30]
    for rot, fh, fv in itertools.product(range(4), (False, True), (False, True)):
        p = pl.Params(rotate=rot, flip_h=fh, flip_v=fv, crop=box)
        back = pl.map_box(pl.map_box(box, p), p, inverse=True)
        assert np.allclose(back, box)
        # cropping after orienting == orienting the cropped source
        assert np.array_equal(pl.prepare(img, p), pl.orient(want, p)), (rot, fh, fv)


def test_full_crop_is_noop():
    img = np.zeros((10, 20, 3), np.uint8)
    assert pl.prepare(img, pl.Params()) is img


def test_library_keeps_original_and_edit(tmp_path):
    lib = Library(tmp_path)
    src = np.random.default_rng(0).integers(0, 255, (30, 40, 3), dtype=np.uint8)
    out = lib.new_path("x", 100, 50, "png")
    pl.save(src, out)
    name = lib.keep_original(src)
    assert lib.keep_original(src) == name  # deduplicated by content
    lib.record_edit(out, name, {"params": {"crop": [0, 0, 0.5, 1]}})
    orig, rec = Library(tmp_path).edit_for(out)  # survives reload
    assert rec["params"]["crop"] == [0, 0, 0.5, 1]
    from PIL import Image
    assert np.array_equal(np.asarray(Image.open(orig)), src)
    assert out in lib.items() and orig not in lib.items()
