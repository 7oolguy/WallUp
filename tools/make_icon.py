"""Builds the app icon: a sunset wallpaper, pixelated left of a before/after handle, sharp on the right.

Run: .venv/bin/python tools/make_icon.py  ->  assets/icon.png (1024), icon.icns (macOS), icon.ico (Windows)
Pure Qt + Pillow, so it needs nothing beyond the app's own dependencies (iconutil ships with macOS).
"""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

OUT = Path(__file__).resolve().parent.parent / "assets"
S = 1024
BODY, OFF, RADIUS = 824, 100, 186  # macOS icon grid: 824 px rounded square centred in 1024
SPLIT = 0.42                        # handle position across the body

SCENE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 824 824">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#1b1446"/><stop offset=".45" stop-color="#6b2f7a"/>
      <stop offset=".75" stop-color="#f0643c"/><stop offset="1" stop-color="#ffb35c"/>
    </linearGradient>
    <radialGradient id="sun" cx=".5" cy=".5" r=".5">
      <stop offset="0" stop-color="#fff4d6"/><stop offset=".6" stop-color="#ffd27a"/><stop offset="1" stop-color="#ffb35c" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="far" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8c3d72"/><stop offset="1" stop-color="#5a2a63"/></linearGradient>
    <linearGradient id="mid" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4a2160"/><stop offset="1" stop-color="#2c1648"/></linearGradient>
    <linearGradient id="near" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#211037"/><stop offset="1" stop-color="#120a22"/></linearGradient>
  </defs>
  <rect width="824" height="824" fill="url(#sky)"/>
  <circle cx="380" cy="480" r="200" fill="url(#sun)"/>
  <circle cx="380" cy="480" r="104" fill="#fff1cf"/>
  <path d="M0 560 L120 470 L210 520 L330 410 L450 500 L560 430 L690 520 L824 450 V824 H0Z" fill="url(#far)"/>
  <path d="M0 640 L140 540 L250 600 L380 500 L520 610 L640 545 L824 640 V824 H0Z" fill="url(#mid)"/>
  <path d="M0 720 L170 630 L300 690 L460 610 L620 700 L740 655 L824 690 V824 H0Z" fill="url(#near)"/>
  <g fill="#ffffff" opacity=".85">
    <circle cx="120" cy="110" r="3"/><circle cx="250" cy="70" r="2"/><circle cx="420" cy="130" r="2.5"/>
    <circle cx="610" cy="90" r="2"/><circle cx="730" cy="170" r="3"/><circle cx="330" cy="200" r="1.8"/>
  </g>
</svg>"""


def render_svg(svg: str, w: int, h: int) -> np.ndarray:
    img = QImage(w, h, QImage.Format.Format_RGBA8888)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return np.frombuffer(img.constBits(), np.uint8).reshape(h, w, 4).copy()


def build() -> Image.Image:
    sharp = Image.fromarray(render_svg(SCENE, BODY, BODY))
    # "Before": the same picture at 16x16, blown up with hard edges, like a tiny Pinterest pin on a 4K screen.
    pix = sharp.resize((16, 16), Image.BOX).resize((BODY, BODY), Image.NEAREST)
    sx = int(BODY * SPLIT)
    body = sharp.copy()
    body.paste(pix.crop((0, 0, sx, BODY)), (0, 0))

    d = ImageDraw.Draw(body)
    d.rectangle((sx - 5, 0, sx + 5, BODY), fill=(255, 255, 255, 235))  # split line
    cy, r = 210, 86  # above the sun, so the sun shows both halves
    shadow = Image.new("RGBA", body.size, 0)
    ImageDraw.Draw(shadow).ellipse((sx - r, cy - r + 10, sx + r, cy + r + 10), fill=(0, 0, 0, 110))
    body = Image.alpha_composite(body, shadow.filter(ImageFilter.GaussianBlur(14)))
    d = ImageDraw.Draw(body)
    d.ellipse((sx - r, cy - r, sx + r, cy + r), fill=(255, 255, 255, 255))
    # Up arrow in the handle: "Up" in WallUp, and the upscale.
    a = (240, 100, 50, 255)
    d.polygon([(sx, cy - 52), (sx + 46, cy - 2), (sx + 18, cy - 2), (sx + 18, cy + 50),
               (sx - 18, cy + 50), (sx - 18, cy - 2), (sx - 46, cy - 2)], fill=a)

    # Rounded square with a soft drop shadow, on a transparent 1024 canvas.
    mask = Image.new("L", (BODY, BODY), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, BODY - 1, BODY - 1), RADIUS, fill=255)
    canvas = Image.new("RGBA", (S, S), 0)
    sh = Image.new("RGBA", (S, S), 0)
    ImageDraw.Draw(sh).rounded_rectangle((OFF, OFF + 12, OFF + BODY, OFF + BODY + 12), RADIUS, fill=(0, 0, 0, 90))
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(18)))
    body.putalpha(Image.fromarray(np.minimum(np.asarray(body)[..., 3], np.asarray(mask))))
    canvas.alpha_composite(body, (OFF, OFF))
    return canvas


def main():
    QGuiApplication(sys.argv[:1] + ["-platform", "offscreen"])
    OUT.mkdir(exist_ok=True)
    icon = build()
    icon.save(OUT / "icon.png")
    # Windows .ico: crop the margin so small sizes stay readable.
    tight = icon.crop((OFF - 8, OFF - 8, OFF + BODY + 8, OFF + BODY + 8))
    tight.save(OUT / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    if sys.platform == "darwin":
        iconset = OUT / "icon.iconset"
        iconset.mkdir(exist_ok=True)
        for s in (16, 32, 128, 256, 512):
            icon.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
            icon.resize((s * 2, s * 2), Image.LANCZOS).save(iconset / f"icon_{s}x{s}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(OUT / "icon.icns")], check=True)
        shutil.rmtree(iconset)
    print("wrote", *sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
