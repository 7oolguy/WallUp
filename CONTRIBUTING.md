# Contributing to WallUp

Thanks for helping. Bug reports, Windows testing and small focused PRs are the most useful right now.

## How changes get in

WallUp is maintained by one person ([@7oolguy](https://github.com/7oolguy)), who decides what goes in. That keeps the app small and consistent.

- **Issues** are the main way to contribute: bugs, Windows test reports, ideas. Anyone can open one.
- **Pull requests** are proposals. Fork the repo, branch from `develop`, and open the PR **against `develop`**. The maintainer reviews it and merges it, changes it, or closes it with a reason.
- **`develop`** is the default branch, where work lands. Only the maintainer pushes to it.
- **`main`** is the release branch. It only accepts a PR from `develop` with a new version number, and nobody can push to it directly. Every merge into `main` makes GitHub build the macOS and Windows apps and publish them as a release.

## Ground rules

- Open an issue before a big change (new feature, new dependency, new model) so we agree on the approach first.
- One topic per PR. Keep diffs small and readable.
- No PyTorch. Models are rebuilt as ONNX from the official weights (`wallup/models.py`); keep the app small.
- New model weights must come from an official release and be pinned by SHA-256.
- Never commit images you don't have the rights to, model files (`*.pth`, `*.onnx`) or build output.

## Setup

```bash
uv venv -p 3.13 .venv            # onnxruntime has no Python 3.15 wheels yet
uv pip install -p .venv/bin/python -e ".[build,dev]"
.venv/bin/python -m wallup
```

Plain `python -m venv .venv && .venv/bin/pip install -e ".[build,dev]"` works too.

## Tests

```bash
.venv/bin/python -m pytest tests -q        # engine, crop maths, library (downloads ~12 MB of weights once)
```

UI flows run headless and save screenshots, so you can check UI changes without clicking around:

```bash
QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/wl PYTHONPATH=. .venv/bin/python tests/ui_smoke.py some.jpg /tmp/shots
QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/wl PYTHONPATH=. .venv/bin/python tests/crop_flow.py some.jpg /tmp/shots
QT_QPA_PLATFORM=offscreen WALLUP_LIBRARY=/tmp/wl PYTHONPATH=. .venv/bin/python tests/preview_flow.py some.jpg
```

Point `WALLUP_LIBRARY` at a throwaway folder so tests never touch your real library. `preview_flow.py` stubs the wallpaper calls, so it never changes your desktop.

## Code style

- Compact, readable code; no speculative abstractions.
- Comments explain *why* and anything non-obvious, not what the line already says.
- Long work (AI, rendering, file I/O) runs off the UI thread through `wallup/ui/workers.py`.
- The editor never modifies the source pixels: edits are `Params`, applied at render time.

## Commits and PRs

- Use [Conventional Commits](https://www.conventionalcommits.org/): `feat(editor): ...`, `fix(windows): ...`, `docs: ...`.
- Fill in the PR template: what changed, how you tested it, and screenshots for UI changes.
- Target `develop`. PRs against `main` fail the `main-guard` check.
- CI runs the test suite on macOS and Windows; it must pass before merge.

## Where help is wanted

- **Windows**: wallpaper setting (`IDesktopWallpaper`), DirectML and the PyInstaller build are written but untested.
- **Linux**: no wallpaper backend yet (GNOME/KDE).
- Issues labelled `good first issue` and `help wanted`.

By contributing you agree your work is released under the [MIT License](LICENSE) and that you follow the [Code of Conduct](CODE_OF_CONDUCT.md).
