"""Color contrast of the light and dark themes, using the WCAG AA minimums."""
from pathlib import Path
import re
import unittest

try:
    from folderpilot.theme import ASSETS, DARK, LIGHT, style_sheet
except ImportError:
    DARK = LIGHT = None


def luminance(color):
    channels = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(first, second):
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@unittest.skipIf(LIGHT is None, 'PySide6 is not installed')
class ThemeContrastTests(unittest.TestCase):
    def test_text_and_focus_have_enough_contrast(self):
        for name, t in (('light', LIGHT), ('dark', DARK)):
            pairs = [(t.primary_text, t.primary, 4.5), (t.primary_text, t.primary_hover, 4.5),
                     ('#FFFFFF', t.accent, 3)]  # check mark
            for background in (t.window, t.surface, t.surface_alt):
                pairs += [(t.text, background, 4.5), (t.muted, background, 4.5), (t.danger, background, 4.5),
                          (t.accent, background, 3)]
            for foreground, background, minimum in pairs:
                with self.subTest(theme=name, foreground=foreground, background=background):
                    self.assertGreaterEqual(contrast(foreground, background), minimum)

    def test_icons_used_by_the_theme_exist(self):
        icons = re.findall(r'url\("([^"]+)"\)', style_sheet(LIGHT))
        self.assertEqual({Path(icon).name for icon in icons}, {'check.svg', 'chevron.svg'})
        for icon in icons:
            self.assertTrue(icon.startswith(ASSETS) and Path(icon).is_file(), icon)


if __name__ == '__main__':
    unittest.main()
