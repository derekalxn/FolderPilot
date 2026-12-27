"""Gemini setup: steps to get a key, Keychain storage, data scope and explicit consent."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QCheckBox, QGroupBox, QFormLayout, QSizePolicy, QScrollArea,
                               QWidget, QFrame)
from .dialogs import confirm
from .gemini import Gemini, GeminiError, GeminiSettings, GeminiSettingsStore, DATA_SCOPES, validate_model
from .keystore import KeyStoreUnavailable, default_keystore, validate_api_key

KEY_PAGE = 'https://aistudio.google.com/apikey'
TERMS_PAGE = 'https://ai.google.dev/gemini-api/terms'
STEPS = (
    'Choose Open Google AI Studio below and sign in with your Google account.',
    'Accept Google\u2019s terms if it asks. For a new account, Google then creates a project and a key.',
    'On the API Keys page, copy your key. If there is none, choose Create API key first.',
    'Come back here, paste the key and choose Test connection. A new key can take a minute to work.',
    'Read what is sent, check both boxes and choose Save and use Gemini.',
    'In the main window, type your instructions and choose Organize my files.',
)


def _wrapped(text, *, secondary=False):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if secondary:
        label.setObjectName('muted')
    return label


class GeminiDialog(QDialog):
    """Nothing is sent to Google until the user tests the key or analyzes with consent."""

    def __init__(self, db, parent=None, *, keystore=None, adapter=Gemini):
        super().__init__(parent)
        self.store = GeminiSettingsStore(db)
        self.keystore = keystore or default_keystore()
        self.adapter = adapter
        self.settings = self.store.load()
        self.saved = False
        self.setWindowTitle('Google Gemini')
        self.setMinimumWidth(560)
        outer = QVBoxLayout(self)
        outer.setSpacing(12)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(12)
        layout.setContentsMargins(0, 0, 12, 0)
        self.scroll = QScrollArea()  # the steps and terms do not fit on a small screen
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll, 1)

        heading = QLabel('Use Google Gemini with your own key')
        heading.setObjectName('sectionTitle')
        layout.addWidget(heading)
        layout.addWidget(_wrapped(
            'Gemini follows the instructions you type. It runs on Google\u2019s servers, not on this Mac, so '
            'FolderPilot sends the data you choose below. Images are never sent, files are never uploaded whole, and '
            'nothing changes until you approve the plan.'))

        steps_box = QGroupBox('How to get your key')
        steps = QVBoxLayout(steps_box)
        for number, text in enumerate(STEPS, 1):
            steps.addWidget(_wrapped(f'{number}. {text}'))
        get_key = QPushButton('Open Google AI Studio\u2026')
        get_key.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(KEY_PAGE)))
        steps.addWidget(get_key, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(steps_box)

        key_box = QGroupBox('API key')
        key_form = QFormLayout(key_box)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setAccessibleName('Gemini API key')
        self.key_status = _wrapped('', secondary=True)
        key_form.addRow(self.key)
        key_form.addRow(self.key_status)
        key_buttons = QHBoxLayout()
        key_buttons.addStretch()
        self.remove_key = QPushButton('Remove saved key')
        self.remove_key.clicked.connect(self.delete_key)
        key_buttons.addWidget(self.remove_key)
        key_form.addRow(key_buttons)
        layout.addWidget(key_box)

        model_box = QGroupBox('Model')
        model_form = QFormLayout(model_box)
        self.model = QLineEdit(self.settings.model)
        self.model.setAccessibleName('Gemini model name')
        model_form.addRow('Model name', self.model)
        layout.addWidget(model_box)

        data_box = QGroupBox('What FolderPilot sends to Google')
        data_layout = QVBoxLayout(data_box)
        self.scope_names = QRadioButton('Names only (recommended)')
        self.scope_names.setToolTip(DATA_SCOPES['names'])
        self.scope_excerpts = QRadioButton('Names and short text excerpts')
        self.scope_excerpts.setToolTip(DATA_SCOPES['excerpts'])
        (self.scope_excerpts if self.settings.scope == 'excerpts' else self.scope_names).setChecked(True)
        data_layout.addWidget(self.scope_names)
        data_layout.addWidget(self.scope_excerpts)
        data_layout.addWidget(_wrapped(
            'Names only sends file and folder names, your instructions and saved preferences. '
            'Excerpts also send up to 1,200 characters of text per file. Images are never sent.'))
        data_layout.addWidget(_wrapped(
            'On Google\u2019s free tier, Google may use what you send to improve its products, and people '
            'may review it. Google asks free-tier users not to send personal or confidential information. '
            'With billing enabled on your key, Google says it does not use prompts to improve its products. '
            'In the European Economic Area, Switzerland and the United Kingdom, Google requires a key with billing.',
            secondary=True))
        terms = QPushButton('Read the Gemini API terms\u2026')
        terms.setFlat(True)
        terms.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(TERMS_PAGE)))
        data_layout.addWidget(terms, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(data_box)

        consent_box = QGroupBox('Your confirmation')
        consent_layout = QVBoxLayout(consent_box)
        consent_layout.addWidget(_wrapped(
            'The key is yours and you use it at your own risk. Anyone who has it can use your quota. If you '
            'turn on billing, Google charges you, not FolderPilot. Suggestions can be wrong, so review each plan.'))
        self.adult = QCheckBox('I am 18 or older, as Google requires.')
        self.adult.setChecked(self.settings.adult_confirmed)
        consent_layout.addWidget(self.adult)
        self.consent = QCheckBox('I accept these risks and agree to send this data to Google.')
        self.consent.setChecked(bool(self.settings.consented_at))
        consent_layout.addWidget(self.consent)
        layout.addWidget(consent_box)

        layout.addStretch()

        self.feedback = _wrapped('', secondary=True)
        outer.addWidget(self.feedback)

        buttons = QHBoxLayout()
        self.test = QPushButton('Test connection')
        self.test.setToolTip('Checks the key and model. No file data is sent.')
        self.test.clicked.connect(self.test_connection)
        buttons.addWidget(self.test)
        buttons.addStretch()
        cancel = QPushButton('Cancel')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save = QPushButton('Save and use Gemini')
        self.save.setDefault(True)
        self.save.setObjectName('primary')
        self.save.clicked.connect(self.save_settings)
        buttons.addWidget(self.save)
        outer.addLayout(buttons)

        self.key.textChanged.connect(self.update_state)
        self.consent.toggled.connect(self.update_state)
        self.adult.toggled.connect(self.update_state)
        self.refresh_saved()
        available = self.screen().availableGeometry().height() if self.screen() else 800
        self.resize(640, min(820, available - 80))

    def saved_key(self):
        try:
            return self.keystore.get()
        except KeyStoreUnavailable as exc:
            self.feedback.setText(str(exc))
            return None

    def current_key(self):
        typed = self.key.text().strip()
        return validate_api_key(typed) if typed else (self.saved_key() if self.has_saved else None)

    def refresh_saved(self):
        # Read the Keychain once per change, not on every keystroke.
        self.has_saved = bool(self.saved_key())
        self.update_state()

    def update_state(self, *_):
        has_saved = self.has_saved
        if has_saved:
            self.key_status.setText('A key is saved in your Mac Keychain. Paste a new one to replace it.')
            self.key.setPlaceholderText('Saved in Keychain')
        elif getattr(self.keystore, 'persistent', True):
            self.key_status.setText('Your key is stored only in your Mac Keychain, never in FolderPilot files.')
            self.key.setPlaceholderText('Paste your Gemini API key')
        else:
            self.key_status.setText('This system has no Keychain. The key is kept only until FolderPilot closes.')
            self.key.setPlaceholderText('Paste your Gemini API key')
        self.remove_key.setEnabled(has_saved)
        has_key = has_saved or bool(self.key.text().strip())
        self.test.setEnabled(has_key)
        self.save.setEnabled(has_key and self.consent.isChecked() and self.adult.isChecked())

    def scope(self):
        return 'excerpts' if self.scope_excerpts.isChecked() else 'names'

    def test_connection(self):
        try:
            key, model = self.current_key(), validate_model(self.model.text())
            if not key:
                raise ValueError('Paste an API key first.')
            QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                self.adapter(key, model, scope='names', timeout=15).check()
            finally:
                QGuiApplication.restoreOverrideCursor()
            self.feedback.setText(f'Connected to {model}. No file data was sent.')
        except (ValueError, GeminiError, KeyStoreUnavailable) as exc:
            self.feedback.setText(str(exc))

    def delete_key(self):
        if not confirm(self, 'Remove key', 'Remove the Gemini API key from your Keychain? '
                                           'Gemini will be turned off until you add a key again.'):
            return
        try:
            self.keystore.delete()
            self.store.save(GeminiSettings(False, self.settings.model, self.settings.scope))
            self.settings = self.store.load()
            self.consent.setChecked(False)
            self.adult.setChecked(False)
            self.feedback.setText('Key removed. Gemini is off.')
        except (KeyStoreUnavailable, ValueError) as exc:
            self.feedback.setText(str(exc))
        self.refresh_saved()

    def save_settings(self):
        try:
            model = validate_model(self.model.text())
            typed = self.key.text().strip()
            if typed:
                self.keystore.set(typed)
            elif not self.has_saved:
                raise ValueError('Paste an API key first.')
            if not self.consent.isChecked():
                raise ValueError('Confirm that you understand what is sent to Google.')
            if not self.adult.isChecked():
                raise ValueError('Confirm that you are 18 or older.')
            same_terms = self.settings.consented_at and self.settings.scope == self.scope()
            consented = self.settings.consented_at if same_terms else self.store.consent_now()
            self.store.save(GeminiSettings(True, model, self.scope(), consented,
                                           adult_confirmed=True, always=self.settings.always))
            self.key.clear()
            self.saved = True
            self.accept()
        except (ValueError, KeyStoreUnavailable) as exc:
            self.feedback.setText(str(exc))
