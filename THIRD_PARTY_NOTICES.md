# Third-party notices

FolderPilot's own code is under the [MIT License](LICENSE). The packaged macOS app also contains the components below, each under its own license. Versions match `packaging/macos/requirements-build.txt`. The full texts are in `packaging/licenses` and, inside the app, in `FolderPilot.app/Contents/Resources/licenses`.

| Component | Version | License | Source |
| --- | --- | --- | --- |
| Qt for Python (PySide6, shiboken6) and the Qt libraries it bundles | 6.12.1 | LGPL-3.0-only (also offered under GPL-2.0/GPL-3.0) | https://code.qt.io/cgit/pyside/pyside-setup.git/ |
| pypdf | 6.21.4 | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| Send2Trash | 1.8.3 | BSD-3-Clause | https://github.com/arsenetar/send2trash |
| Python runtime and the libraries it includes, such as OpenSSL | 3.13 | PSF License and others, see `Python-and-bundled-libraries.txt` | https://www.python.org/ |
| PyInstaller bootloader | 6.22.3 | GPL-2.0 with a bootloader exception that allows distributing bundled apps under any license | https://github.com/pyinstaller/pyinstaller |

## LGPL and Qt

Qt and PySide6 are used under the LGPL-3.0. The app loads them as separate dynamic libraries inside `FolderPilot.app/Contents/Frameworks`, so you can replace them with your own compatible build. Their source code is available at the link above. FolderPilot does not modify Qt or PySide6.

Qt itself includes third-party code, such as FreeType, HarfBuzz, libpng and PDFium. `Qt-third-party.txt`, next to the other license texts, lists the parts relevant to this app with their licenses. Qt Virtual Keyboard, which is not offered under the LGPL, is excluded from the app.

## Optional services

Ollama is not bundled. It is optional, installed by the user, and governed by its own terms.
