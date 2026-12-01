"""Wallpaper library: a plain folder of images plus a small JSON file for favourites.

Each saved wallpaper also remembers its untouched original (in `.originals/`, shared by
content hash) and the edit that made it, so "Edit" can redo the crop/framing from full quality.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from send2trash import send2trash

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
META = ".wallup.json"
ORIGINALS = ".originals"


class Library:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._meta = self._load()

    # Plain folder on purpose: users can add or remove files in Finder/Explorer too.
    def items(self, favorites_only: bool = False) -> list[Path]:
        files = [p for p in self.root.iterdir() if p.suffix.lower() in IMAGE_EXT and not p.name.startswith(".")]
        if favorites_only:
            files = [p for p in files if self.is_favorite(p)]
        return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)

    def new_path(self, stem: str, w: int, h: int, ext: str) -> Path:
        base = f"{stem}_{w}x{h}"
        p, n = self.root / f"{base}.{ext}", 2
        while p.exists():
            p, n = self.root / f"{base}-{n}.{ext}", n + 1
        return p

    def is_favorite(self, p: Path) -> bool:
        return p.name in self._meta["favorites"]

    def toggle_favorite(self, p: Path) -> bool:
        fav = self._meta["favorites"]
        fav.remove(p.name) if p.name in fav else fav.append(p.name)
        self._save()
        return p.name in fav

    def trash(self, p: Path) -> None:
        send2trash(str(p))  # recoverable, never a hard delete
        if p.name in self._meta["favorites"]:
            self._meta["favorites"].remove(p.name)
        rec = self._meta["edits"].pop(p.name, None)
        self._save()
        # Its original goes too (also to the Trash) once no other wallpaper uses it.
        if rec and not any(r.get("original") == rec.get("original") for r in self._meta["edits"].values()):
            orig = self.root / ORIGINALS / rec.get("original", "")
            if orig.is_file():
                send2trash(str(orig))

    # ---------------------------------------------------------------- originals + edits
    def keep_original(self, arr) -> str:
        """Store the source pixels once (PNG, lossless); returns its file name. Thread-safe: no metadata."""
        from .pipeline import save  # pipeline never imports library, so no cycle

        h = hashlib.sha1(f"{arr.shape}".encode())
        h.update(memoryview(arr.tobytes()))
        name = f"{h.hexdigest()[:16]}.png"
        path = self.root / ORIGINALS / name
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            save(arr, path)
        return name

    def record_edit(self, out: Path, original: str, edit: dict) -> None:
        self._meta["edits"][out.name] = {"original": original, **edit}
        self._save()

    def edit_for(self, p: Path) -> tuple[Path, dict] | None:
        """(original file, edit) for a wallpaper saved by WallUp, if its original is still there."""
        rec = self._meta["edits"].get(p.name)
        if not rec:
            return None
        orig = self.root / ORIGINALS / rec.get("original", "")
        return (orig, rec) if orig.is_file() else None

    def _load(self) -> dict:
        try:
            m = json.loads((self.root / META).read_text("utf-8"))
        except (OSError, ValueError):
            m = {}
        m.setdefault("favorites", [])
        m.setdefault("edits", {})
        return m

    def _save(self) -> None:
        (self.root / META).write_text(json.dumps(self._meta, indent=1), "utf-8")
