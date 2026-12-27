from pathlib import Path
import re
from runpy import run_path


root = Path(SPECPATH).resolve().parents[1]
version = run_path(str(root / 'folderpilot' / '__init__.py'))['__version__']

notices = [(str(root / name), 'licenses') for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md')]
notices.append((str(root / 'packaging' / 'licenses' / '*.txt'), 'licenses'))
icons = [(str(root / 'folderpilot' / 'assets' / '*.svg'), 'folderpilot/assets')]
fonts = [(str(root / 'folderpilot' / 'assets' / 'fonts' / '*.ttf'), 'folderpilot/assets/fonts')]
analysis = Analysis([str(root / 'main.py')], pathex=[str(root)], datas=notices + icons + fonts)
# Qt Virtual Keyboard is GPL-only and unused here. It is also the only reason Qt Quick is collected.
unused = re.compile(r'Qt(VirtualKeyboard|Qml|Quick)|qtvirtualkeyboard')
analysis.binaries = [item for item in analysis.binaries if not unused.search(item[0])]
analysis.datas = [item for item in analysis.datas if not unused.search(item[0])]
executable = EXE(
    PYZ(analysis.pure), analysis.scripts, [],
    exclude_binaries=True,
    name='FolderPilot',
    console=False,
    upx=False,
)
distribution = COLLECT(
    executable, analysis.binaries, analysis.datas,
    name='FolderPilot',
    upx=False,
)
app = BUNDLE(
    distribution,
    name='FolderPilot.app',
    icon=str(root / 'packaging' / 'macos' / 'FolderPilot.icns'),
    bundle_identifier='org.folderpilot.desktop',
    version=version,
)
