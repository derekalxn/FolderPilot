"""Bounded visual inputs for an explicitly enabled local provider."""
import base64
from hashlib import sha256
import os
from pathlib import Path
import stat

from .core import signature

IMAGE_FORMATS = {'.png': b'png', '.jpg': b'jpeg', '.jpeg': b'jpeg', '.webp': b'webp'}
MAX_INPUT = 8 * 1024 * 1024
MAX_PIXELS = 24_000_000
MAX_EDGE = 1024
MAX_PDF_PAGES = 40
VERSION = 1


def _read_visual(root, name, fingerprint):
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or signature(before) != fingerprint:
                raise ValueError('File changed before visual analysis.')
            if before.st_size > MAX_INPUT:
                raise ValueError('File exceeds the visual analysis size limit.')
            data = stream.read(MAX_INPUT + 1)
            if len(data) > MAX_INPUT or signature(os.fstat(stream.fileno())) != fingerprint:
                raise ValueError('File changed during visual analysis.')
    finally:
        os.close(root_fd)
    return data


def _resize(size):
    from PySide6.QtCore import QSize, Qt
    if max(size.width(), size.height()) <= MAX_EDGE:
        return size
    return size.scaled(QSize(MAX_EDGE, MAX_EDGE), Qt.AspectRatioMode.KeepAspectRatio)


def _jpeg(data, ext):
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtGui import QImageReader
    source = QBuffer()
    source.setData(QByteArray(data))
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    if ext == '.pdf':
        # QtPdf renders an in-memory document and consumes no document paths.
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtPdf import QPdfDocument
        if not isinstance(QGuiApplication.instance(), QGuiApplication):
            raise ValueError('PDF vision requires the desktop application.')
        document = QPdfDocument()
        document.load(source)
        if document.status() != QPdfDocument.Status.Ready or not 0 < document.pageCount() <= MAX_PDF_PAGES:
            raise ValueError('PDF is unreadable or exceeds the page limit.')
        size = document.pagePointSize(0)
        if not size.isValid() or min(size.width(), size.height()) < 1:
            raise ValueError('Invalid PDF page dimensions.')
        from PySide6.QtCore import QSize
        scale = min(MAX_EDGE / max(size.width(), size.height()), 2.0)
        image = document.render(0, QSize(max(1, int(size.width() * scale)), max(1, int(size.height() * scale))))
    else:
        reader = QImageReader(source, IMAGE_FORMATS[ext])
        reader.setDecideFormatFromContent(False)
        reader.setAutoTransform(True)
        size = reader.size()
        if not size.isValid() or not 0 < size.width() * size.height() <= MAX_PIXELS:
            raise ValueError('Image is unreadable or exceeds the pixel limit.')
        reader.setScaledSize(_resize(size))
        image = reader.read()
    if image.isNull():
        raise ValueError('Visual input could not be decoded.')
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(output, 'JPEG', 82):
        raise ValueError('Visual input could not be encoded.')
    return bytes(output.data())


def _encode_preview(ext, data):
    return base64.b64encode(_jpeg(data, ext)).decode('ascii')


def visual_input(root, name, fingerprint, *, has_text, cache=None):
    ext = Path(name).suffix.lower()
    if ext not in IMAGE_FORMATS and (ext != '.pdf' or has_text):
        return None
    data = _read_visual(root, name, fingerprint)
    if ext == '.pdf' and not data.startswith(b'%PDF-'):
        raise ValueError('Invalid PDF header.')
    encoded = cache.extract(ext, data, _encode_preview) if cache else _encode_preview(ext, data)
    return sha256(encoded.encode('ascii')).hexdigest(), encoded
