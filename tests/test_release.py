"""Release checks that do not need a build."""
from pathlib import Path
import re
import unittest

from folderpilot import __version__

ROOT = Path(__file__).resolve().parents[1]


class ReleaseTests(unittest.TestCase):
    def test_public_docs_name_the_current_version(self):
        for name in ('README.md', 'PRIVACY.md', 'CHANGELOG.md'):
            self.assertIn(__version__, (ROOT / name).read_text(), name)

    def test_license_texts_are_present(self):
        for name in ('lgpl-3.0', 'gpl-3.0', 'pypdf', 'Send2Trash', 'PyInstaller', 'Python-and-bundled-libraries',
                     'Qt-third-party'):
            self.assertGreater((ROOT / 'packaging/licenses' / f'{name}.txt').stat().st_size, 1000, name)

    def test_public_docs_have_no_broken_local_links(self):
        for path in (*ROOT.glob('*.md'), ROOT / 'docs/GUIDE.md'):
            for link in re.findall(r'\]\((?!https?:|#|mailto:)([^)#]+)', path.read_text()):
                self.assertTrue((path.parent / link).exists(), f'{path.name}: {link}')


if __name__ == '__main__':
    unittest.main()
