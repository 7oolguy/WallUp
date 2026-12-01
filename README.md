# WallUp

[![CI](https://github.com/7oolguy/WallUp/actions/workflows/ci.yml/badge.svg)](https://github.com/7oolguy/WallUp/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Makes small or pixelated images (Pinterest, phone pics, old wallpapers) sharp enough for 4K/5K screens.
Desktop app for macOS and Windows: AI upscale, frame it to your screen, adjust, save to a library, set as wallpaper.

## Features

- **AI upscale 4×** with Real-ESRGAN, running on the GPU (CoreML on Mac, DirectML on Windows, CPU fallback).
  - *Photo / general* (`realesr-general-x4v3`): photos, paintings and most images; cleans JPEG blocks.
    Every newly opened image starts on this model.
  - *Anime / line art* (`realesr-animevideov3`): only drawings with clean ink lines; it draws dark outlines on every edge.
  - **Denoise slider** (photo model): blends the normal and "weak denoise" weights (the official DNI method).
    Low keeps grain and texture, high removes noise and blocks. It starts at a value that matches the
    image's JPEG compression (estimated from its quantization tables): 100% for heavily compressed files.
  - **Clean JPEG artifacts**: a brightness median and a light colour blur before the AI, so it doesn't sharpen
    compression specks into fake detail (e.g. around a bright sun). On by itself for heavily compressed JPEGs.
- **Fit to screen**: your connected displays (detected in physical pixels), 4K, 5K, 1440p, 1080p, ultrawide, phone, or custom.
  - *Fill*: crops to fill; drag the picture to reframe, Zoom slider to crop tighter.
  - *Fit*: shows the whole image on a blurred, darkened fill.
- **Editor**: rotate, flip, exposure, contrast, saturation, warmth, sharpen (double-click a slider to reset it).
- **Crop** (non-destructive): free or locked ratio (output size, original, 16:9, 21:9, 1:1…), rule-of-thirds guides,
  Return applies, Esc cancels. The crop is only a setting; the original pixels are never changed, and rotating or flipping later keeps it.
- **Before / after**: drag the split line; scroll to zoom, `100%` shows real pixels. "Before" = same edit with a plain resize.
- **Open from anywhere**: Open, drag & drop (files or images from a browser), paste an image or an image link (⌘V / Ctrl+V), or *From link*.
  Pinterest links (`i.pinimg.com/736x/...`) load the `/originals/` file first, which is often much bigger.
- **Preview on desktop**: sets the edit (or a library image) as the real wallpaper on one or all displays, minimises WallUp
  and shows a floating **Keep / Revert** bar (Return / Esc). Revert restores each screen's previous wallpaper;
  Keep saves the render to the library. Quitting during a preview reverts.
  If another app rotates your wallpapers, it may override the preview.
- **Originals kept**: each library save also stores the untouched source in `.originals/` (lossless PNG, shared by content hash)
  and the edit in `.wallup.json`. *Edit* on a library image re-opens the original with that edit, so a new crop or framing starts from full quality.
  Moving a wallpaper to the Trash also trashes its original once nothing else uses it.
- **Library**: `~/Pictures/WallUp` (a plain folder, so you can manage it in Finder/Explorer too); favourites, set as wallpaper per display or on all, move to Trash.

## How it works

| Step | What happens | Why |
|---|---|---|
| Load | Image to RGB, EXIF rotation applied, transparency put on black | Wallpapers have no alpha |
| AI | Image split in 256 px tiles with 16 px overlap, each run through the model, seams cropped | Fixed tile shape keeps CoreML fast and memory flat; ~0.4 s for 736×1308 on an M-series Mac |
| Skip | If the source is already big enough for the target, no AI runs | Downscaling never needs it |
| Frame | Crop box worked out in normalised coordinates, applied to the 4× result with Lanczos | Same edit applies to the original for the "before" view |
| Finish | Colour adjustments, then unsharp mask scaled to the output size | The preview and the export look the same |

- **No PyTorch.** The official `.pth` weights are read with a restricted unpickler (only tensor-rebuild globals allowed, so a tampered file cannot run code)
  and rebuilt as an ONNX graph (`wallup/models.py`). App size: ~200 MB, not ~700 MB.
- **Models are downloaded on first use** from the official [Real-ESRGAN releases](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0)
  and checked against pinned SHA-256 hashes. A mismatch is deleted and refused.
  Stored in `~/Library/Application Support/WallUp/models` (macOS) or `%LOCALAPPDATA%\WallUp\models` (Windows).
- Limits: the AI gives 4×. Bigger jumps (e.g. a 480 px wide pin to 4K) are 4× AI plus a plain resize, and the app says so.
  The 4× result is capped at 140 MP; larger sources are shrunk first.

## Run from source

```bash
uv venv -p 3.13 .venv            # onnxruntime has no Python 3.15 wheels yet
uv pip install -p .venv/bin/python -e ".[build]" pytest
.venv/bin/python -m wallup [image]
```

## Tests

```bash
.venv/bin/python -m pytest tests -q                       # engine, framing, safe loader
WALLUP_LIBRARY=/tmp/wl .venv/bin/python tests/ui_smoke.py some.jpg /tmp/shots   # drives the UI, saves screenshots
```

## Build

```bash
.venv/bin/pyinstaller --noconfirm wallup.spec   # macOS: dist/WallUp.app · Windows: dist/WallUp/WallUp.exe
```

Ready-made builds come from [Releases](https://github.com/7oolguy/WallUp/releases): GitHub builds them on every merge into `main`
(macOS Apple Silicon; Windows is experimental and untested).

Not signed yet. On macOS, open the app once, then go to System Settings → Privacy & Security → **Open Anyway**
(macOS 15+ removed the right-click → Open shortcut).

## Status

- macOS: tested on Apple Silicon (M5 Max, macOS 26).
- Windows: written against the documented APIs (DirectML, `IDesktopWallpaper`), **not tested yet**.

## Contributing

Issues are welcome, especially Windows testing. PRs go to `develop` and are reviewed by the maintainer; `main` only takes
release PRs from `develop`, and each merge builds and publishes a release. See [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md).
Security problems: see [SECURITY.md](SECURITY.md).

## License, credits and use

- WallUp is released under the [MIT License](LICENSE).
- Real-ESRGAN models © Xintao Wang et al., BSD-3-Clause.
- Use only for images you have the right to use: your own, Creative Commons, public domain, or for personal wallpaper use where the source allows it.
