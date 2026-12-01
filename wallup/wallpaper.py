"""Set, snapshot and restore the desktop wallpaper per display.

macOS: NSWorkspace. Windows: IDesktopWallpaper (per-monitor). The snapshot/restore pair
powers "Preview on desktop": try a wallpaper for real, then keep it or put the old one back.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Display:
    name: str
    width: int    # physical pixels
    height: int
    x: int        # logical origin, used to match OS screen objects
    y: int


# A snapshot is a list of (screen key, wallpaper path, OS-specific options).
Snapshot = list[tuple[object, str, object]]


def set_wallpaper(path: Path, display: Display | None = None) -> None:
    """display=None sets every display."""
    path = Path(path).resolve()
    if sys.platform == "darwin":
        _set_macos(path, display)
    elif sys.platform == "win32":
        _set_windows(path, display)
    else:
        raise RuntimeError("Setting the wallpaper is supported on macOS and Windows only.")


def snapshot(display: Display | None = None) -> Snapshot:
    """Current wallpaper of `display` (or all displays), for restore()."""
    if sys.platform == "darwin":
        return _snapshot_macos(display)
    if sys.platform == "win32":
        return _snapshot_windows(display)
    return []


def restore(snap: Snapshot) -> None:
    if sys.platform == "darwin":
        _restore_macos(snap)
    elif sys.platform == "win32":
        _restore_windows(snap)


# ---------------------------------------------------------------- macOS

def _ns_screens(display: Display | None) -> list:
    from AppKit import NSScreen

    screens = list(NSScreen.screens())
    if display is None:
        return screens
    found = [s for s in screens if _ns_matches(s, display)]
    if not found:
        raise RuntimeError(f"Display not found: {display.name}")
    return found


def _ns_id(screen) -> int:
    # Stable while the display stays connected; survives screen order changes.
    return int(screen.deviceDescription()["NSScreenNumber"])


def _ns_matches(screen, d: Display) -> bool:
    # Names match on recent macOS; frame x/width is the fallback (both in points).
    try:
        if str(screen.localizedName()) == d.name:
            return True
    except AttributeError:
        pass
    f = screen.frame()
    scale = screen.backingScaleFactor()
    return int(f.origin.x) == d.x and int(f.size.width * scale) == d.width


def _set_macos(path: Path, display: Display | None) -> None:
    from AppKit import (NSImageScaleProportionallyUpOrDown, NSWorkspace,
                        NSWorkspaceDesktopImageAllowClippingKey, NSWorkspaceDesktopImageScalingKey)
    from Foundation import NSURL

    ws, url = NSWorkspace.sharedWorkspace(), NSURL.fileURLWithPath_(str(path))
    opts = {NSWorkspaceDesktopImageScalingKey: NSImageScaleProportionallyUpOrDown,
            NSWorkspaceDesktopImageAllowClippingKey: True}  # fill the screen, crop if needed
    for s in _ns_screens(display):
        ok, err = ws.setDesktopImageURL_forScreen_options_error_(url, s, opts, None)
        if not ok:
            raise RuntimeError(str(err))


def _snapshot_macos(display: Display | None) -> Snapshot:
    from AppKit import NSWorkspace

    ws = NSWorkspace.sharedWorkspace()
    out = []
    for s in _ns_screens(display):
        url = ws.desktopImageURLForScreen_(s)
        if url is not None:
            out.append((_ns_id(s), str(url.path()), dict(ws.desktopImageOptionsForScreen_(s) or {})))
    return out


def _restore_macos(snap: Snapshot) -> None:
    from AppKit import NSScreen, NSWorkspace
    from Foundation import NSURL

    ws = NSWorkspace.sharedWorkspace()
    screens = {_ns_id(s): s for s in NSScreen.screens()}
    for sid, path, opts in snap:
        s = screens.get(sid)
        if s is not None:  # display unplugged meanwhile: nothing to restore
            ws.setDesktopImageURL_forScreen_options_error_(NSURL.fileURLWithPath_(path), s, opts, None)


# ---------------------------------------------------------------- Windows
# Untested on real Windows yet: written against the documented IDesktopWallpaper COM API.

def _win_api():
    import comtypes
    import comtypes.client
    from comtypes import COMMETHOD, GUID, HRESULT
    from ctypes import POINTER, Structure, c_long, c_uint, c_wchar_p
    from ctypes.wintypes import LPCWSTR

    class RECT(Structure):
        _fields_ = [("left", c_long), ("top", c_long), ("right", c_long), ("bottom", c_long)]

    class IDesktopWallpaper(comtypes.IUnknown):
        _iid_ = GUID("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
        _methods_ = [
            COMMETHOD([], HRESULT, "SetWallpaper", (["in"], LPCWSTR, "monitorID"), (["in"], LPCWSTR, "wallpaper")),
            COMMETHOD([], HRESULT, "GetWallpaper", (["in"], LPCWSTR, "monitorID"), (["out"], POINTER(c_wchar_p), "wallpaper")),
            COMMETHOD([], HRESULT, "GetMonitorDevicePathAt", (["in"], c_uint, "monitorIndex"), (["out"], POINTER(c_wchar_p), "monitorID")),
            COMMETHOD([], HRESULT, "GetMonitorDevicePathCount", (["out"], POINTER(c_uint), "count")),
            COMMETHOD([], HRESULT, "GetMonitorRECT", (["in"], LPCWSTR, "monitorID"), (["out"], POINTER(RECT), "displayRect")),
        ]

    clsid = GUID("{C2CF3110-460E-4fc1-B9D0-8A1C0C9CC4BD}")
    return comtypes.client.CreateObject(clsid, interface=IDesktopWallpaper)


def _win_monitors(dw, display: Display | None) -> list[str]:
    ids = [dw.GetMonitorDevicePathAt(i) for i in range(dw.GetMonitorDevicePathCount())]
    if display is None:
        return ids
    for mid in ids:
        r = dw.GetMonitorRECT(mid)
        if r.left == display.x and r.top == display.y:
            return [mid]
    raise RuntimeError(f"Display not found: {display.name}")


def _set_windows(path: Path, display: Display | None) -> None:
    dw = _win_api()
    for mid in _win_monitors(dw, display):
        dw.SetWallpaper(mid, str(path))


def _snapshot_windows(display: Display | None) -> Snapshot:
    dw = _win_api()
    return [(mid, dw.GetWallpaper(mid), None) for mid in _win_monitors(dw, display)]


def _restore_windows(snap: Snapshot) -> None:
    dw = _win_api()
    for mid, path, _ in snap:
        if path:
            dw.SetWallpaper(mid, path)
