"""Makes the picture of the calibration image of the virtual reality: src/pyris/engine/vr/calibration.npz. Only needed to change it.

    uv run python tools/calibration_image.py

All directions around the animal, from 180 degrees left to 180 right and from 50 below the eye to 50 above, first row below. scene.py puts it on the screen.
"""

import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPen  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PER_DEG, HIGHEST = 8, 50
WORDS = {0: "AHEAD", 90: "RIGHT", 180: "BEHIND", -180: "BEHIND", -90: "LEFT"}


def draw() -> np.ndarray:
    w, h = 360 * PER_DEG, 2 * HIGHEST * PER_DEG
    image = QImage(w, h, QImage.Format.Format_Grayscale8)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    family = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(ROOT / "labstyle" / "fonts" / "SourceSans3-Semibold.ttf")))[0]

    def at(right, up):
        return QPointF((right + 180) * PER_DEG, (HIGHEST - up) * PER_DEG)

    def grey(v):
        return QColor(v, v, v)

    def label(words, right, up, size, half_width, half_height):
        font = QFont(family)
        font.setPixelSize(round(size * PER_DEG))
        box = QRectF(at(right - half_width, up + half_height), at(right + half_width, up - half_height))
        p.fillRect(box, grey(0))
        p.setFont(font)
        p.setPen(grey(255))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, words)

    for i, right in enumerate(range(-180, 180, 15)):
        for j, up in enumerate(range(-60, 60, 15)):
            p.fillRect(QRectF(at(right, up + 15), at(right + 15, up)), grey(35 if (i + j) % 2 else 85))
    for right in range(-180, 181, 30):
        p.setPen(QPen(grey(255), (1.6 if right % 90 == 0 else 0.7) * PER_DEG))
        p.drawLine(at(right, -HIGHEST), at(right, HIGHEST))
    for up in range(-45, 46, 15):
        p.setPen(QPen(grey(255), (1.4 if up == 0 else 0.6) * PER_DEG))
        p.drawLine(at(-180, up), at(180, up))
    for right in range(-180, 181, 30):
        words = WORDS.get(right)
        label(words or f"{'R' if right > 0 else 'L'}{abs(right)}", right, 22.5, 6.5 if words else 7, 11 if words else 8, 4.5)
    for right in (-105, -45, 45, 105):
        for up in (30, 15, 0, -15, -30):
            label(f"{up:+d}" if up else "0", right, up, 7, 5, 3.4)
    p.end()
    return np.frombuffer(image.constBits(), np.uint8).reshape(h, image.bytesPerLine())[::-1, :w].copy()


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    np.savez_compressed(ROOT / "src" / "pyris" / "engine" / "vr" / "calibration.npz", image=draw())
