"""Visual theme: one set of design tokens rendered as a Qt style sheet for light and dark.

Fusion is used as the base style so the style sheet looks the same on every platform
and does not mix with the older native widget rendering.
"""
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette


@dataclass(frozen=True)
class Tokens:
    window: str
    surface: str
    surface_alt: str
    border: str
    text: str
    muted: str
    primary: str
    primary_hover: str
    primary_text: str
    accent: str
    accent_soft: str
    danger: str


# Brand colours, see BRAND.md. White text goes on primary; accent is for focus and small marks.
LIGHT = Tokens(window='#F5F5F7', surface='#FFFFFF', surface_alt='#F9F9FB', border='#E3E3E8',
               text='#1D1D1F', muted='#6E6E73', primary='#4F46E5', primary_hover='#4338CA',
               primary_text='#FFFFFF', accent='#4F46E5', accent_soft='rgba(79, 70, 229, 0.12)', danger='#D70015')
DARK = Tokens(window='#161618', surface='#1F1F22', surface_alt='#26262A', border='#34343A',
              text='#F5F5F7', muted='#9A9AA2', primary='#4F46E5', primary_hover='#4338CA',
              primary_text='#FFFFFF', accent='#7C78F0', accent_soft='rgba(124, 120, 240, 0.28)', danger='#FF6961')

RADIUS = 10
ASSETS = (Path(__file__).resolve().parent / 'assets').as_posix()
_CONFIGURED = set()


def is_dark(app=None):
    app = app or QGuiApplication.instance()
    hints = app.styleHints() if app else None
    scheme = getattr(hints, 'colorScheme', None)
    if callable(scheme):
        value = scheme()
        if value == Qt.ColorScheme.Dark:
            return True
        if value == Qt.ColorScheme.Light:
            return False
    return bool(app) and app.palette().color(QPalette.ColorRole.Window).lightness() < 128


def style_sheet(t):
    r = RADIUS
    return f"""
QWidget {{ color: {t.text}; font-family: "Inter"; font-size: 13px; }}
QWidget#appRoot, QDialog {{ background: {t.window}; }}
QFrame#card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r + 4}px; }}
QLabel#title {{ font-size: 26px; font-weight: 800; }}
QLabel#tagline, QLabel#muted {{ color: {t.muted}; }}
QLabel#badge {{ color: {t.muted}; background: {t.surface}; border: 1px solid {t.border};
               border-radius: 11px; padding: 3px 10px; font-size: 12px; }}
QLabel#emptyTitle {{ font-size: 18px; font-weight: 600; }}
QLabel#emptyBody {{ color: {t.muted}; font-size: 14px; }}
QWidget#emptyState {{ background: transparent; }}
QLabel#sectionTitle {{ font-size: 15px; font-weight: 600; }}

QPushButton, QToolButton {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r - 2}px;
                           padding: 6px 14px; font-weight: 500; }}
QPushButton:hover, QToolButton:hover {{ background: {t.surface_alt}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t.muted}; background: transparent; }}
QPushButton:focus, QToolButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#primary {{ background: {t.primary}; color: {t.primary_text}; border: 2px solid {t.primary}; font-weight: 600;
                      padding: 7px 18px; }}
QPushButton#primary:hover {{ background: {t.primary_hover}; }}
QPushButton#primary:focus {{ border: 2px solid {t.text}; }}
QPushButton#primary:disabled {{ background: {t.accent_soft}; color: {t.muted}; border-color: transparent; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; color: {t.muted}; padding: 5px 9px; }}
QPushButton#ghost:hover, QPushButton#ghost:checked {{ background: {t.accent_soft}; color: {t.text}; }}
QPushButton#ghost:focus {{ border: 1px solid {t.accent}; color: {t.text}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

QLineEdit, QPlainTextEdit, QComboBox {{ background: {t.surface}; border: 1px solid {t.border};
                                        border-radius: {r - 2}px; padding: 8px 10px;
                                        selection-background-color: {t.primary}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border: 1px solid {t.accent}; }}
QComboBox:disabled {{ color: {t.muted}; background: transparent; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{ASSETS}/chevron.svg"); width: 12px; height: 12px; }}

QGroupBox {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r}px;
            margin-top: 14px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {t.muted}; }}

QTableWidget {{ background: {t.surface}; alternate-background-color: {t.surface_alt}; border: none;
               gridline-color: transparent; selection-background-color: {t.accent_soft};
               selection-color: {t.text}; }}
QTableWidget::item {{ padding: 6px 8px; border: none; }}
QHeaderView::section {{ background: {t.surface}; color: {t.muted}; border: none;
                        border-bottom: 1px solid {t.border}; padding: 8px; font-size: 12px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t.surface}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.border}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}

QMenu {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: {r - 2}px; padding: 4px; }}
QMenu::item {{ padding: 6px 14px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.accent_soft}; }}
QProgressBar {{ background: {t.surface_alt}; border: none; border-radius: 4px; height: 8px; text-align: center; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator, QGroupBox::indicator, QTableWidget::indicator {{ width: 12px; height: 12px; border: 1px solid {t.muted};
                                             border-radius: 4px; background: {t.surface}; }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QTableWidget::indicator:checked {{ background: {t.accent}; border-color: {t.accent};
                                                             image: url("{ASSETS}/check.svg"); }}
QCheckBox::indicator:focus, QGroupBox::indicator:focus {{ width: 10px; height: 10px;
                                                         border: 2px solid {t.text}; }}
QCheckBox::indicator:disabled, QGroupBox::indicator:disabled {{ border-color: {t.border}; }}
QRadioButton::indicator {{ width: 12px; height: 12px; border: 1px solid {t.muted}; border-radius: 7px;
                           background: {t.surface}; }}
QRadioButton::indicator:checked {{ width: 6px; height: 6px; border: 4px solid {t.accent}; background: {t.primary_text}; }}
QRadioButton:focus {{ text-decoration: underline; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; padding: 6px; }}
"""


def apply_theme(app=None, *, dark=None):
    """Apply the theme for the current system color scheme. Safe to call again on change."""
    app = app or QGuiApplication.instance()
    if app is None:
        return None
    tokens = DARK if (is_dark(app) if dark is None else dark) else LIGHT
    if id(app) not in _CONFIGURED:
        _CONFIGURED.add(id(app))
        app.setStyle('Fusion')
        for path in sorted((Path(ASSETS) / 'fonts').glob('*.ttf')):
            QFontDatabase.addApplicationFont(str(path))
        hints = app.styleHints()
        changed = getattr(hints, 'colorSchemeChanged', None)
        if changed is not None:
            changed.connect(lambda *_: apply_theme(app))
    palette = QPalette()
    for role, value in ((QPalette.ColorRole.Window, tokens.window), (QPalette.ColorRole.Base, tokens.surface),
                        (QPalette.ColorRole.AlternateBase, tokens.surface_alt), (QPalette.ColorRole.Text, tokens.text),
                        (QPalette.ColorRole.WindowText, tokens.text), (QPalette.ColorRole.Button, tokens.surface),
                        (QPalette.ColorRole.ButtonText, tokens.text), (QPalette.ColorRole.Highlight, tokens.primary),
                        (QPalette.ColorRole.HighlightedText, tokens.primary_text),
                        (QPalette.ColorRole.PlaceholderText, tokens.muted), (QPalette.ColorRole.Mid, tokens.border)):
        palette.setColor(role, QColor(value))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setFamily('Inter')
    if font.pointSizeF() < 12:
        font.setPointSizeF(13)
    app.setFont(font)
    app.setStyleSheet(style_sheet(tokens))
    return tokens
