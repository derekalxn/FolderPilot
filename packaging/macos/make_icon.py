"""Rebuild FolderPilot.icns from the logo. Run it only when the logo changes."""
from pathlib import Path
import subprocess
import tempfile

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

HERE = Path(__file__).resolve().parent
LOGO = HERE.parents[1] / 'folderpilot/assets/logo.svg'
BODY = 824 / 1024  # macOS leaves this margin around the rounded square

app = QGuiApplication([])
logo = QSvgRenderer(str(LOGO))
with tempfile.TemporaryDirectory(suffix='.iconset') as folder:
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            pixels = size * scale
            image = QImage(pixels, pixels, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            body = pixels * BODY
            logo.render(painter, QRectF((pixels - body) / 2, (pixels - body) / 2, body, body))
            painter.end()
            assert image.save(f'{folder}/icon_{size}x{size}{"@2x" if scale == 2 else ""}.png')
    subprocess.run(['/usr/bin/iconutil', '-c', 'icns', folder, '-o', HERE / 'FolderPilot.icns'], check=True)
