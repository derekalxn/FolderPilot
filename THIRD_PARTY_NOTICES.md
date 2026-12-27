# Third-party notices

FolderPilot's own code is under the [MIT License](LICENSE). The packaged macOS app also contains the components below, each under its own license. Versions match `packaging/macos/requirements-build.txt`. The full texts are in `packaging/licenses` and, inside the app, in `FolderPilot.app/Contents/Resources/licenses`.

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Qt for Python (PySide6, shiboken6) | 6.12.1 | LGPL-3.0-only (also offered under GPL-2.0/GPL-3.0) | [Exact sources](#lgpl-and-qt) |
| Qt libraries and plugins, except QtPdf | 6.12.1 | LGPL-3.0-only (also offered under GPL-2.0/GPL-3.0) | [Exact sources](#lgpl-and-qt) |
| QtPdf and its image plugin | 6.140.0 | LGPL-3.0-only (also offered under GPL-2.0/GPL-3.0) | [Exact sources](#lgpl-and-qt) |
| pypdf | 6.21.4 | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| Send2Trash | 1.8.3 | BSD-3-Clause | https://github.com/arsenetar/send2trash |
| Python runtime and the libraries it includes, such as OpenSSL | 3.13 | PSF License and others, see `Python-and-bundled-libraries.txt` | https://www.python.org/ |
| Inter font (Regular, Medium, SemiBold and ExtraBold) | 4.1 | SIL Open Font License 1.1 | https://github.com/rsms/inter |
| PyInstaller bootloader | 6.22.3 | GPL-2.0 with a bootloader exception that allows distributing bundled apps under any license | https://github.com/pyinstaller/pyinstaller |

## LGPL and Qt

Qt and PySide6 are used under the LGPL-3.0. The app loads them as separate dynamic libraries inside `FolderPilot.app/Contents/Frameworks`, so you can replace them with your own compatible build. FolderPilot does not modify Qt or PySide6.

You do not need these files to use FolderPilot. They are the complete source code for the Qt and PySide6 versions in the app, published by the Qt Project:

| Source archive | Covers | Size | SHA-256 |
| --- | --- | --- | --- |
| [qtbase-everywhere-src-6.12.1.tar.xz](https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtbase-everywhere-src-6.12.1.tar.xz) | QtCore, QtDBus, QtGui, QtNetwork, QtOpenGL, QtWidgets and their plugins | 52 MB | `cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53` |
| [qtsvg-everywhere-src-6.12.1.tar.xz](https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtsvg-everywhere-src-6.12.1.tar.xz) | QtSvg and its plugins | 2 MB | `6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1` |
| [qtimageformats-everywhere-src-6.12.1.tar.xz](https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qtimageformats-everywhere-src-6.12.1.tar.xz) | ICNS, HEIF, JPEG 2000, TGA, TIFF, WBMP and WebP plugins | 2 MB | `20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608` |
| [qttranslations-everywhere-src-6.12.1.tar.xz](https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules/qttranslations-everywhere-src-6.12.1.tar.xz) | Qt translations | 2 MB | `5d537a0b849df9a0586fb20435ce232bc3e21e95025134f6ea8f5cc19622158a` |
| [qtwebengine-everywhere-src-6.140.0.tar.xz](https://download.qt.io/official_releases/qtwebengine/6.140/6.140.0/src/qtwebengine-everywhere-src-6.140.0.tar.xz) | QtPdf and its plugin, including PDFium | 582 MB | `82352854a1d01dfe6abeefaf023554e4722c1d7df48ba3ce0078f6c0a9c7e1a3` |
| [pyside-setup-everywhere-src-6.12.1.tar.xz](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/pyside-setup-everywhere-src-6.12.1.tar.xz) | PySide6 and shiboken6 | 18 MB | `0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300` |

If a link stops working, open an issue in the [FolderPilot repository](https://github.com/folderpilot/FolderPilot/issues) and we will provide the same source another way.

Qt itself includes third-party code, such as FreeType, HarfBuzz, libpng and PDFium. `Qt-third-party.txt`, next to the other license texts, lists the parts relevant to this app with their licenses. Qt Virtual Keyboard, which is not offered under the LGPL, is excluded from the app.

## Optional services

Ollama is not bundled. It is optional, installed by the user, and governed by its own terms.
