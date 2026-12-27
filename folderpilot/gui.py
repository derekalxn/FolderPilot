"""Initial PySide6 desktop interface; delegates all moves to the engine."""
from collections import Counter
from dataclasses import replace
from pathlib import Path
import sqlite3
from threading import Event
from PySide6.QtCore import QEvent, QSize, QThread, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QMenuBar, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFileDialog, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QMessageBox, QInputDialog, QComboBox, QCheckBox, QDialog, QProgressBar, QLineEdit, QGroupBox, QPlainTextEdit,
    QStackedWidget, QToolButton, QMenu, QFrame, QStyle)
from .core import allow_risk, preview, resolve_conflict, change_destination, send_all, skip_move, root_path
from .execution import apply, recover, undo
from .filetypes import NAMES
from .history import History, check_database_location
from .organization import classify, folder_tree
from .risk_gui import RiskDialog
from .dialogs import confirm
from .duplicate_gui import DuplicateDialog
from .labels import count, folder_summary, local_time
from .resolution import Decision
from .unified import apply_unified, duplicate_actions, organization_plan
from .rules import RuleStore
from .rules_gui import RulesDialog
from .smart import smart_preview, Ollama, safe_name
from .memory import MemoryStore, PersonalContext, NOTE_LIMIT
from .analysis_cache import AnalysisCache
from .learning import LearningStore
from .gemini import Gemini, GeminiSettingsStore
from .keystore import default_keystore, KeyStoreUnavailable
from .theme import apply_theme, ASSETS

STATUS_LABELS = {'ready': 'Ready', 'conflict': 'Conflict', 'blocked': 'Blocked', 'skipped': 'Skipped'}


class SmartWorker(QThread):
    def __init__(self, folder, rules, model, instructions, parent=None, personal_context=None, cache=None, types=()):
        super().__init__(parent)
        self.folder, self.rules, self.model, self.instructions = folder, rules, model, instructions
        self.personal_context = personal_context
        self.cache = cache
        self.types = types
        self.cancelled = Event()
        self.report = None
        self.error = None

    def run(self):
        try:
            self.report = smart_preview(self.folder, rules=self.rules, model=self.model,
                                        instructions=self.instructions, personal_context=self.personal_context, cancelled=self.cancelled.is_set, cache=self.cache, types=self.types)
        except Exception as exc:
            self.error = str(exc)

class SmartProgress(QDialog):
    def __init__(self, worker, parent=None):
        super().__init__(parent)
        self.worker = worker
        worker.setParent(self)
        self.setWindowTitle('Organizing your files')
        layout = QVBoxLayout(self)
        self.message = QLabel('Reading files, planning changes and checking duplicates. No files will be moved.')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        progress = QProgressBar(); progress.setRange(0,0); layout.addWidget(progress)
        self.cancel = QPushButton('Cancel analysis'); self.cancel.clicked.connect(self.request_cancel); layout.addWidget(self.cancel)
        worker.finished.connect(self.accept)

    def request_cancel(self):
        self.worker.cancelled.set()
        if self.worker.model is not None:
            self.worker.model.cancel()
        self.cancel.setEnabled(False)
        self.message.setText('Cancelling analysis…')

    def reject(self):
        if self.worker.isRunning():
            self.request_cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker.isRunning():
            self.request_cancel(); event.ignore()
        else:
            super().closeEvent(event)


class ApplyWorker(QThread):
    def __init__(self, plan, history, report, decisions, parent):
        super().__init__(parent)
        self.plan, self.history = plan, history
        self.report, self.decisions = report, decisions
        self.batch, self.issues, self.error = None, (), None

    def run(self):
        try:
            if self.report is None:
                self.batch = apply(self.plan, self.history)
            else:
                result = apply_unified(self.plan, self.report, self.decisions, self.history, confirmed=True)
                self.batch, self.issues = result.batch, result.issues
        except Exception as exc:
            self.error = str(exc)


class ApplyProgress(QDialog):
    def __init__(self, worker, parent):
        super().__init__(parent)
        self.setWindowTitle('Applying approved changes')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Verifying files and applying your choices…'))
        progress = QProgressBar()
        progress.setRange(0, 0)
        layout.addWidget(progress)
        worker.finished.connect(self.accept)

    def reject(self):
        pass


class Window(QWidget):
    def __init__(self, db):
        super().__init__()
        self.history = History(db)
        self.rules = RuleStore(db)
        self.memory = MemoryStore(db)
        self.cache = AnalysisCache(db)
        self.learning = LearningStore(db)
        self.plan = None
        self.smart_report = None
        self.duplicate_decisions = ()
        self.selected_root = None
        self.setWindowTitle('FolderPilot · Developer Preview')
        self.resize(1100, 740)
        self.keystore = default_keystore()
        self.gemini_store = GeminiSettingsStore(db)
        apply_theme(QApplication.instance())
        self.setObjectName('appRoot')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 14)
        layout.setSpacing(10)

        # Header: identity on the left, which engine will analyze on the right.
        header = QHBoxLayout()
        identity = QHBoxLayout(); identity.setSpacing(12)
        self.logo = QLabel()
        self.update_logo()
        title = QLabel('FolderPilot')
        title.setObjectName('title')
        tagline = QLabel('Your files. Understood.')
        tagline.setObjectName('tagline')
        identity.addWidget(self.logo); identity.addWidget(title); identity.addWidget(tagline, alignment=Qt.AlignmentFlag.AlignBottom)
        header.addLayout(identity)
        header.addStretch()
        self.engine_label = QLabel()
        self.engine_label.setTextFormat(Qt.TextFormat.PlainText)
        self.engine_label.setObjectName('badge')
        self.engine_label.setAccessibleName('Analysis engine')
        header.addWidget(self.engine_label, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(header)

        # Steps 1 and 2 live on one card: folder, instructions, primary action.
        card = QFrame(); card.setObjectName('card')
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(10)
        bar = QHBoxLayout()
        self.choose = QPushButton('Choose folder…')
        self.choose.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
        self.choose.clicked.connect(self.select_folder)
        bar.addWidget(self.choose)
        self.path = QLabel('No folder selected')
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path.setAccessibleName('Selected folder')
        self.path.setObjectName('muted')
        bar.addWidget(self.path, 1)
        card_layout.addLayout(bar)

        # Step 2: optional instructions and the one primary action.
        ask = QHBoxLayout()
        self.instructions = QLineEdit()
        self.instructions.setPlaceholderText('Optional: tell AI (Gemini) how you like things, e.g. "group by project, keep names"')
        self.instructions.setMaxLength(2000)
        self.instructions.setAccessibleName('Instructions for AI')
        self.instructions.returnPressed.connect(self.organize_smart)
        ask.addWidget(self.instructions, 1)
        self.smart_button = QPushButton('Organize my files')
        self.smart_button.setObjectName('primary')
        self.smart_button.setToolTip('Creates a plan to review. Nothing moves until you approve it. (⌘↩)')
        self.smart_button.clicked.connect(self.organize_smart)
        ask.addWidget(self.smart_button)
        card_layout.addLayout(ask)

        # Which files to plan, and an optional existing folder for all of them.
        scope = QHBoxLayout()
        self.type_filter = QComboBox()
        self.type_filter.setAccessibleName('File type')
        self.type_filter.setToolTip('Plan only one kind of file. The rest stay where they are.')
        self.send_to = QComboBox()
        self.send_to.setAccessibleName('Send to folder')
        self.send_to.setToolTip('Choose a file type first. Then send those files to any folder or subfolder that already exists.')
        for text, combo, stretch in (('File type', self.type_filter, 0), ('Send to', self.send_to, 1)):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(16)
            label = QLabel(text)
            label.setBuddy(combo)
            scope.addWidget(label)
            scope.addWidget(combo, stretch)
        card_layout.addLayout(scope)
        self.choices_root = None
        self.load_choices()
        self.type_filter.activated.connect(self.type_changed)
        self.send_to.activated.connect(self.send_to_changed)

        # Analysis summary and follow-up actions that only appear when relevant.
        summary = QHBoxLayout()
        self.smart_summary = QLabel('Choose a folder or start directly. Smart analysis suggests names, destinations and finds duplicates.')
        self.smart_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.smart_summary.setWordWrap(True)
        summary.addWidget(self.smart_summary, 1)
        self.analysis_details = QPushButton('View analysis notes…')
        self.analysis_details.clicked.connect(self.show_analysis_notes)
        self.analysis_details.hide()
        summary.addWidget(self.analysis_details)
        self.review_duplicates = QPushButton('Review duplicates…')
        self.review_duplicates.setEnabled(False)
        self.review_duplicates.clicked.connect(self.review_smart_duplicates)
        summary.addWidget(self.review_duplicates)
        self.review_risks = QPushButton('Review risky moves\u2026')
        self.review_risks.clicked.connect(self.review_risky_moves)
        self.review_risks.hide()
        summary.addWidget(self.review_risks)
        card_layout.addLayout(summary)
        layout.addWidget(card)

        # Secondary tools in one quiet row instead of a stack of full-width buttons.
        tools = QHBoxLayout()
        self.setup_button = QPushButton('Set up local AI…')
        self.setup_button.clicked.connect(self.setup_ai)
        self.gemini_button = QPushButton('Set up Gemini…')
        self.gemini_button.setToolTip('Optional. Uses your own Google API key, stored in your Mac Keychain.')
        self.gemini_button.clicked.connect(self.setup_gemini)
        self.memory_button = QPushButton('My preferences…')
        self.memory_button.clicked.connect(self.edit_memory)
        self.show_history = QPushButton('History / Undo…')
        self.show_history.clicked.connect(self.history_dialog)
        self.settings_button = QPushButton('Settings && advanced tools…')
        self.settings_button.setCheckable(True)
        for button in (self.setup_button, self.gemini_button, self.memory_button, self.show_history, self.settings_button):
            button.setObjectName('ghost')
            tools.addWidget(button)
        tools.addStretch()
        layout.addLayout(tools)

        self.ai_settings = QGroupBox('Use AI for every analysis')
        self.ai_settings.setCheckable(True)
        self.ai_settings.setToolTip('When this is off, AI is used only if you type instructions, and Gemini follows them.')
        self.ai_settings.setChecked(bool(self.memory.model()) or self.gemini_store.load().always)
        ai_layout = QVBoxLayout(self.ai_settings)
        ai_layout.setContentsMargins(0, 0, 0, 0)  # the theme already pads group boxes
        self.ai_engine = QComboBox()
        self.ai_engine.addItem('Local model on this Mac (Ollama)', 'ollama')
        self.ai_engine.addItem('Google Gemini (cloud, your API key)', 'gemini')
        self.ai_engine.setAccessibleName('AI engine')
        # Gemini is the default engine. A saved local model is the user's own earlier choice.
        self.ai_engine.setCurrentIndex(self.ai_engine.findData('ollama' if self.memory.model() else 'gemini'))
        ai_layout.addWidget(self.ai_engine)
        self.ollama_panel = QWidget()
        ollama_layout = QVBoxLayout(self.ollama_panel); ollama_layout.setContentsMargins(0, 0, 0, 0)
        self.ai_note = QLabel('Install a local Ollama model, disable cloud in Ollama, and enable only if\n'
                              'you consent to sending file excerpts to that service on this Mac.')
        ollama_layout.addWidget(self.ai_note)
        self.model_name = QLineEdit(); self.model_name.setPlaceholderText('Installed model name'); self.model_name.setText(self.memory.model())
        self.vision_enabled = QCheckBox('Analyze images and eligible PDFs for this session')
        self.vision_enabled.setToolTip('Sends small previews to the same local Ollama service.')
        ollama_row = QHBoxLayout()
        ollama_row.addWidget(self.model_name, 1)
        ollama_row.addWidget(self.vision_enabled)
        ollama_layout.addLayout(ollama_row)
        self.vision_enabled.toggled.connect(self.invalidate_smart)
        ai_layout.addWidget(self.ollama_panel)
        self.gemini_panel = QWidget()
        gemini_layout = QHBoxLayout(self.gemini_panel); gemini_layout.setContentsMargins(0, 0, 0, 0)
        self.gemini_status = QLabel(); self.gemini_status.setWordWrap(True)
        gemini_layout.addWidget(self.gemini_status, 1)
        gemini_manage = QPushButton('Gemini settings…'); gemini_manage.clicked.connect(self.setup_gemini)
        gemini_layout.addWidget(gemini_manage)
        ai_layout.addWidget(self.gemini_panel)
        self.ai_engine.currentIndexChanged.connect(self.update_engine)
        # This button is outside the checkable group so disabling can be persisted too.
        self.save_ai = QPushButton('Save AI choice for future sessions')
        self.save_ai.clicked.connect(self.save_ai_choice)
        layout.addWidget(self.ai_settings)
        layout.addWidget(self.save_ai, alignment=Qt.AlignmentFlag.AlignLeft)
        self.ai_settings.hide()
        self.save_ai.hide()
        bar = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItem('Hybrid organization', 'hybrid')
        self.mode.addItem('Standard categories', 'standard')
        self.mode.currentIndexChanged.connect(self.reanalyze)
        bar.addWidget(self.mode)
        duplicates = QPushButton('Find duplicates…')
        duplicates.clicked.connect(self.find_duplicates)
        bar.addWidget(duplicates)
        personal = QPushButton('Personal rules…')
        personal.clicked.connect(self.edit_rules)
        bar.addWidget(personal)
        self.use_rules = QCheckBox('Use personal rules')
        self.use_rules.setChecked(True)
        self.use_rules.toggled.connect(self.reanalyze)
        bar.addWidget(self.use_rules)
        bar.addStretch()
        advanced = QGroupBox('Advanced tools')
        bar.setContentsMargins(0, 0, 0, 0)
        advanced.setLayout(bar)
        layout.addWidget(advanced)
        advanced.hide()
        self.settings_button.toggled.connect(self.ai_settings.setVisible)
        self.settings_button.toggled.connect(self.save_ai.setVisible)
        self.settings_button.toggled.connect(advanced.setVisible)

        # Results: a friendly empty state until a plan exists.
        self.results = QStackedWidget()
        self.empty_state = QWidget()
        self.empty_state.setObjectName('emptyState')
        empty = QVBoxLayout(self.empty_state)
        empty.addStretch()
        for text, name in (('No plan yet', 'emptyTitle'),
                            ('Choose a folder and select Organize my files. FolderPilot proposes names and '
                             'destinations and finds exact duplicates.\nNothing changes until you approve, and '
                             'History / Undo can restore eligible moves.',
                             'emptyBody')):
            label = QLabel(text)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setObjectName(name)
            empty.addWidget(label)
        empty.addStretch()
        self.results.addWidget(self.empty_state)
        self.table = QTableWidget(0,5)
        self.table.setHorizontalHeaderLabels(['Current file', 'Proposed path or action', 'Status', 'Reason', 'Details'])
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(0, 220)
        self.table.setColumnWidth(3, 260)
        self.table.setColumnWidth(4, 140)
        # Long paths keep their start and end visible; full text stays in the tooltip.
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName('Proposed changes')
        self.results.addWidget(self.table)
        results_card = QFrame(); results_card.setObjectName('card')
        results_layout = QVBoxLayout(results_card); results_layout.setContentsMargins(6, 6, 6, 6)
        results_layout.addWidget(self.results)
        layout.addWidget(results_card, 1)
        self.status = QLabel('Select a test folder to begin.')
        self.status.setObjectName('muted')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)

        # Actions on the selected row on the left; the approval on the right.
        bottom = QHBoxLayout()
        self.redirect = QPushButton('Change destination…')
        self.redirect.clicked.connect(self.redirect_selected)
        bottom.addWidget(self.redirect)
        self.rename = QPushButton('Edit name…')
        self.rename.clicked.connect(self.rename_selected)
        bottom.addWidget(self.rename)
        self.skip = QPushButton('Skip file')
        self.skip.clicked.connect(self.skip_selected)
        bottom.addWidget(self.skip)
        more = QToolButton()
        more.setText('More ▾')
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(more)
        self.resolve = more_menu.addAction('Resolve selected conflict…')
        self.resolve.triggered.connect(self.resolve_selected)
        self.remember = more_menu.addAction('Remember correction for this folder…')
        self.remember.triggered.connect(self.remember_correction)
        more.setMenu(more_menu)
        more.setAccessibleName('More actions for the selected file')
        bottom.addWidget(more)
        self.resolve_all = QPushButton('Keep both for all conflicts')
        self.resolve_all.setToolTip('Proposes unique names for every conflicting file.')
        self.resolve_all.clicked.connect(self.resolve_all_conflicts)
        bottom.addWidget(self.resolve_all)
        self.table.currentCellChanged.connect(self.update_selected_actions)
        bottom.addStretch()
        self.execute = QPushButton('Apply changes…')
        self.execute.setObjectName('primary')
        self.execute.clicked.connect(self.apply_plan)
        bottom.addWidget(self.execute)
        layout.addLayout(bottom)
        # Wrapped labels do not count in Qt's minimum height, so reserve their second line.
        for label in (self.smart_summary, self.status):
            label.setMinimumHeight(2 * label.fontMetrics().lineSpacing())
        self.build_menus()
        self.instructions.textChanged.connect(self.invalidate_smart)
        self.instructions.textChanged.connect(self.show_engine)
        self.ai_settings.toggled.connect(self.invalidate_smart)
        self.ai_settings.toggled.connect(self.update_engine)
        self.model_name.textChanged.connect(self.invalidate_smart)
        self.update_engine()
        self.refresh()

    def update_logo(self):
        dark = QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128
        name = 'logo-dark.svg' if dark else 'logo.svg'
        self.logo.setPixmap(QIcon(f'{ASSETS}/{name}').pixmap(QSize(28, 28), self.devicePixelRatio()))

    def changeEvent(self, event):
        # apply_theme sets a new palette when macOS switches between light and dark.
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, 'logo'):
            self.update_logo()
        super().changeEvent(event)

    def build_menus(self):
        """Mirror the main commands in menus, most with a shortcut.

        Command-Return only analyzes; applying needs the separate Shift variant.
        """
        self.menus = QMenuBar(self)
        self.layout().setMenuBar(self.menus)
        self.commands = []
        for title, entries in (
            ('File', ((self.choose, 'Ctrl+O'), (self.smart_button, 'Ctrl+Return'),
                      (self.show_history, 'Ctrl+Y'), (self.settings_button, 'Ctrl+,'))),
            ('Plan', ((self.review_duplicates, 'Ctrl+D'), (self.review_risks, 'Ctrl+R'), (self.redirect, 'Ctrl+L'), (self.rename, 'Ctrl+E'),
                      (self.remember, None), (self.skip, 'Ctrl+K'), (self.resolve, None),
                      (self.resolve_all, None), (self.execute, 'Ctrl+Shift+Return'))),
        ):
            menu = self.menus.addMenu(title)
            for button, shortcut in entries:
                if isinstance(button, QAction):  # already an action in the More menu
                    menu.addAction(button)
                    continue
                action = QAction(button.text(), self)
                # Qt otherwise moves items such as Settings by guessing from their text.
                action.setMenuRole(QAction.MenuRole.NoRole)
                if shortcut:
                    action.setShortcut(QKeySequence(shortcut))
                action.triggered.connect(button.click)
                menu.addAction(action)
                self.commands.append((action, button))

    def sync_menus(self):
        for action, button in self.commands:
            action.setEnabled(button.isEnabled())

    def invalidate_smart(self, *_):
        if self.smart_report is not None:
            self.plan = None
            self.smart_report = None
            self.smart_summary.setText('Preferences or AI settings changed. Analyze again to create a fresh plan.')
            self.refresh()

    def show_path(self, folder):
        text = str(folder)
        metrics = self.path.fontMetrics()
        width = max(self.path.width(), 360)
        self.path.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width))
        self.path.setToolTip(text)

    def engine(self):
        """The engine the next analysis will use: None, 'ollama' or 'gemini'."""
        if self.ai_settings.isChecked():
            return self.ai_engine.currentData()
        # Instructions need a language model. Gemini is the default one.
        return 'gemini' if self.instructions.text().strip() else None

    def update_engine(self, *_):
        engine = self.ai_engine.currentData()
        self.ollama_panel.setVisible(engine == 'ollama')
        self.gemini_panel.setVisible(engine == 'gemini')
        settings = self.gemini_store.load()
        if settings.enabled:
            sent = 'names and short excerpts' if settings.scope == 'excerpts' else 'names only'
            self.gemini_status.setText(f'Ready: {settings.model}, sends {sent}. Key in your Mac Keychain.')
        else:
            self.gemini_status.setText('Not set up. Add your API key and review what is sent to Google.')
        self.gemini_button.setText('Gemini settings…' if settings.enabled else 'Set up Gemini…')
        self.show_engine()
        self.invalidate_smart()

    def show_engine(self, *_):
        current = self.engine()
        if current == 'gemini':
            self.engine_label.setText('AI: Google Gemini (cloud)')
        elif current == 'ollama':
            self.engine_label.setText('AI: local model on this Mac')
        else:
            self.engine_label.setText('AI off · local heuristics')

    def setup_gemini(self):
        from .gemini_gui import GeminiDialog
        dialog = GeminiDialog(self.history.path, self, keystore=self.keystore)
        dialog.exec()
        if dialog.saved:
            self.ai_engine.setCurrentIndex(self.ai_engine.findData('gemini'))
        self.update_engine()
        if dialog.saved:
            self.smart_summary.setText('Gemini is ready. It runs when you type instructions. Review every plan before applying.')
        return dialog.saved

    def gemini_model(self):
        """The adapter for this analysis, or None when the user still has to set it up."""
        settings = self.gemini_store.load()
        if not settings.enabled:
            return None
        try:
            key = self.keystore.get()
        except KeyStoreUnavailable as exc:
            raise ValueError(str(exc)) from None
        if not key:
            return None
        return Gemini(key, settings.model, scope=settings.scope)

    def setup_ai(self):
        from .ai_setup_gui import SetupDialog
        dialog = SetupDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_model:
            try:
                self.memory.save_model(dialog.selected_model)
                self.model_name.setText(dialog.selected_model)
                self.ai_engine.setCurrentIndex(self.ai_engine.findData('ollama'))
                self.ai_settings.setChecked(True)
                self.invalidate_smart()
                self.smart_summary.setText('Local AI passed the synthetic setup check. Ready to analyze; review all proposed changes.')
                self.setup_button.setText('Local AI settings…')
            except Exception as exc:
                self.error(exc)

    def save_ai_choice(self):
        try:
            if self.ai_settings.isChecked() and self.ai_engine.currentData() == 'gemini':
                settings = self.gemini_store.load()
                if not settings.enabled:
                    raise ValueError('Set up Gemini first.')
                self.gemini_store.save(replace(settings, always=True))
                self.memory.save_model('')
                self.smart_summary.setText('Gemini will be used for every analysis. No files changed.')
                return
            model = self.model_name.text().strip() if self.ai_settings.isChecked() else ''
            if self.ai_settings.isChecked() and not model:
                raise ValueError('Enter an installed local model name first.')
            if model and not confirm(self, 'Remember local AI consent',
                    'Enable this local model in future sessions? Filenames, excerpts and saved preferences will be sent to your local Ollama service when you analyze. Disable Ollama cloud features first.'):
                return
            settings = self.gemini_store.load()
            if settings.always:
                self.gemini_store.save(replace(settings, always=False))
            self.memory.save_model(model)
            self.smart_summary.setText('AI choice saved. No files changed.' if model else
                                       'AI is off unless you type instructions. Gemini follows them. No files changed.')
        except Exception as exc:
            self.error(exc)

    def edit_memory(self):
        try:
            context = self.memory.context(self.selected_root)
            dialog = QDialog(self); dialog.setWindowTitle('Personal AI memory'); dialog.resize(620, 480)
            layout = QVBoxLayout(dialog)
            intro = QLabel('Describe how you like your files organized. Only what you explicitly save is remembered. The AI you use reads these notes during analysis, so Gemini sends them to Google; saved rules still take precedence.')
            intro.setWordWrap(True); layout.addWidget(intro)
            layout.addWidget(QLabel('All folders'))
            global_note = QPlainTextEdit(context.global_preferences); global_note.setPlaceholderText('e.g. Group school documents by subject. Keep descriptive filenames.'); layout.addWidget(global_note)
            layout.addWidget(QLabel('Selected folder only'))
            local_note = QPlainTextEdit(context.folder_preferences); local_note.setEnabled(bool(self.selected_root)); layout.addWidget(local_note)
            def clear():
                if confirm(dialog, 'Clear memory', 'Remove saved AI notes, cached suggestions and learning examples for every folder? Personal rules and file history are not affected.'):
                    self.memory.clear(); self.cache.clear(); self.learning.clear(); global_note.clear(); local_note.clear(); self.invalidate_smart()
            cache_toggle = QCheckBox('Reuse previous AI analyses (local cache)')
            cache_toggle.setChecked(self.learning.enabled('cache')); layout.addWidget(cache_toggle)
            learn_toggle = QCheckBox('Learn from successful destination corrections')
            learn_toggle.setChecked(self.learning.enabled('learning')); layout.addWidget(learn_toggle)
            def save_options():
                self.learning.set_enabled('cache', cache_toggle.isChecked())
                self.learning.set_enabled('learning', learn_toggle.isChecked())
                if not cache_toggle.isChecked(): self.cache.clear()
                if not learn_toggle.isChecked(): self.learning.clear()
            def save_all():
                try:
                    context = PersonalContext(global_note.toPlainText(), local_note.toPlainText())
                    self.memory.save_context(self.selected_root, context)
                    save_options()
                    dialog.accept(); self.invalidate_smart()
                except Exception as exc:
                    self.error(exc)
            clear_cache = QPushButton('Clear AI analysis cache'); clear_cache.clicked.connect(self.cache.clear); layout.addWidget(clear_cache)
            clear_evidence = QPushButton('Clear learning examples'); clear_evidence.clicked.connect(self.learning.clear); layout.addWidget(clear_evidence)
            patterns = QPushButton('Review learned suggestions…'); patterns.clicked.connect(lambda: self.review_learning(dialog)); layout.addWidget(patterns)
            bar = QHBoxLayout(); layout.addLayout(bar)
            reset = QPushButton('Clear all saved AI notes'); reset.clicked.connect(clear); bar.addWidget(reset)
            cancel = QPushButton('Cancel'); cancel.clicked.connect(dialog.reject); bar.addWidget(cancel)
            ok = QPushButton('Save preferences'); ok.clicked.connect(save_all); bar.addWidget(ok)
            dialog.exec()
        except Exception as exc:
            self.error(exc)

    def review_learning(self, parent=None):
        if not self.selected_root:
            self.error('Select a folder first.'); return
        try:
            suggestions = self.learning.suggestions(self.selected_root, self.rules.list())
            if self.memory.context(self.selected_root):
                self.error('Saved AI preferences already exist. Edit them directly to avoid conflicting learned rules.'); return
            if not suggestions:
                QMessageBox.information(parent or self, 'Learned preferences', 'No consistent new pattern yet. Three distinct corrected files with the same extension and destination are needed.'); return
            for pattern in suggestions:
                if confirm(parent or self, 'Remember pattern?',
                    f'You moved {pattern.description()} to {pattern.destination}. Remember this match in the selected folder? This creates an editable personal rule.'):
                    self.rules.save(pattern.rule(self.selected_root)); self.invalidate_smart()
        except Exception as exc:
            self.error(exc)

    def remember_correction(self):
        i = self.table.currentRow()
        if self.plan is None or i < 0:
            self.error('Select a corrected file first.'); return
        move = self.plan.moves[i]
        if move.status not in ('ready', 'conflict'):
            self.error('Select a ready or conflicting file.'); return
        proposed = f'For similar files to {move.source}, prefer {move.category}/. Example preferred filename: {move.name}.'
        note, ok = QInputDialog.getMultiLineText(self, 'Remember correction', 'Edit the example to reflect your intended preference. Save for this folder only. No file will move.', proposed)
        if ok and note.strip():
            try:
                existing = self.memory.context(str(self.plan.root)).folder_preferences
                combined = '\n'.join(x for x in (existing, note.strip()) if x)
                self.memory.save(str(self.plan.root), combined)
                # Keep the user's current preview intact; the note is for future analyses.
                self.smart_summary.setText('Preference remembered for future analyses of this folder. Your current preview is unchanged.')
            except Exception as exc:
                self.error(exc)

    def error(self, exc):
        QMessageBox.warning(self, 'FolderPilot', str(exc))

    def organize_smart(self):
        folder = self.selected_root or QFileDialog.getExistingDirectory(self, 'Choose folder to organize')
        if not folder:
            return
        # Never leave an older actionable plan visible while a new one runs.
        self.plan = None
        self.smart_report = None
        self.smart_summary.setText('Analyzing…')
        self.refresh()
        try:
            folder = root_path(folder)
            check_database_location(folder, self.history.path)
            self.selected_root = str(folder)
            self.show_path(folder)
            self.load_choices()
            model = None
            instructions = self.instructions.text()
            engine = self.engine()
            if engine == 'gemini':
                model = self.gemini_model()
                if model is None and self.setup_gemini():
                    model = self.gemini_model()
                if model is None:
                    self.smart_summary.setText('Nothing was analyzed or sent. Set up Gemini, turn on a local model in '
                                               'Settings, or clear the instructions.')
                    return
            elif engine == 'ollama':
                model = Ollama(self.model_name.text().strip(), vision=self.vision_enabled.isChecked())
            worker = SmartWorker(folder, self.rules.list() if self.use_rules.isChecked() else (), model, instructions, personal_context=self.memory.context(str(folder)), cache=self.cache if self.learning.enabled('cache') else None, types=self.types())
            progress = SmartProgress(worker, self)
            QTimer.singleShot(0, worker.start)
            progress.exec()
            worker.wait()
            if worker.cancelled.is_set():
                self.smart_summary.setText('Analysis cancelled. No files changed. Run Organize my files to try again.')
                return
            if worker.error:
                raise ValueError(worker.error)
            if worker.report is None:
                raise ValueError('Analysis did not return a report. Try again.')
            self.smart_report = worker.report
            self.duplicate_decisions = tuple(Decision() for _ in worker.report.duplicates.groups)
            self.review_duplicates.setEnabled(bool(worker.report.duplicates.groups))
            self.plan = self.directed(worker.report.plan)
            self.selected_root = str(self.plan.root)
            self.show_path(self.plan.root)
            renamed = sum(m.source != m.name and m.status in ('ready','conflict') for m in self.plan.moves)
            duplicates = len(worker.report.duplicates.groups)
            engine = {'gemini': 'Google Gemini', 'ollama': 'Local AI'}.get(engine, 'Local heuristics (AI off)')
            facts = [engine, count(renamed, 'suggested rename'), count(duplicates, 'exact duplicate group')]
            if worker.report.explicit_routes:
                facts.append(count(worker.report.explicit_routes, 'explicit destination'))
            if worker.report.ai_suggestions:
                facts.append(count(worker.report.ai_suggestions, 'AI suggestion'))
            if worker.report.cache_hits:
                facts.append(count(worker.report.cache_hits, 'reused batch', 'reused batches'))
            self.smart_summary.setText(' · '.join(facts) + '. Review before applying.')
            self.refresh()
        except Exception as exc:
            self.plan = None
            self.smart_report = None
            self.smart_summary.setText('Analysis failed. No new plan is available.')
            self.refresh()
            self.error(exc)

    def show_analysis_notes(self):
        if not self.smart_report or not self.smart_report.warnings:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Analysis notes')
        dialog.resize(650, 350)
        layout = QVBoxLayout(dialog)
        intro = QLabel('Some analysis steps could not be completed. Review these notes before applying changes.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText('\n'.join(self.smart_report.warnings))
        layout.addWidget(details)
        close = QPushButton('Close')
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def review_smart_duplicates(self):
        if not self.plan or not self.smart_report:
            return
        dialog = DuplicateDialog(self.plan.root, self.history, self, report=self.smart_report.duplicates,
                                 staged=self.duplicate_decisions)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                organization_plan(self.plan, self.smart_report.duplicates, dialog.staged)
            except ValueError as exc:
                self.error(exc)
                return
            self.duplicate_decisions = dialog.staged
            self.refresh()

    def select_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Choose folder to analyze')
        if folder:
            try:
                self.smart_report = None
                self.review_duplicates.setEnabled(False)
                self.smart_summary.setText('Standard preview. Select Organize my files for content analysis.')
                check_database_location(folder, self.history.path)
                self.plan = preview(folder, self.mode.currentData(), rules=self.rules.list() if self.use_rules.isChecked() else ())
                self.selected_root = str(self.plan.root)
                self.show_path(self.plan.root)
                kept = self.types()
                self.load_choices()
                if kept:  # the new folder may have none of that type, so start from every file
                    self.type_filter.setCurrentIndex(0)
                    self.send_to.setCurrentIndex(0)
                    self.send_to.setEnabled(False)
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.plan = None
                self.selected_root = None
                self.path.setText('No folder selected')
                self.error(exc)
            self.refresh()

    def edit_rules(self):
        try:
            dialog = RulesDialog(self.rules, self.plan.root if self.plan else None, self)
            dialog.exec()
            if dialog.changed and self.plan:
                self.reanalyze(0)
        except Exception as exc:
            self.plan = None
            self.refresh()
            self.error(exc)

    def find_duplicates(self):
        folder = QFileDialog.getExistingDirectory(self, 'Choose folder to scan for duplicates',
                                                  str(self.plan.root) if self.plan else '')
        if folder:
            try:
                check_database_location(folder, self.history.path)
            except (OSError, ValueError) as exc:
                self.error(exc)
                return
            dialog = DuplicateDialog(folder, self.history, self)
            dialog.exec()
            if dialog.changed and self.plan:
                self.reanalyze(0)

    def reanalyze(self, _index):
        if self.plan is None:
            return
        root = self.plan.root
        self.smart_report = None
        self.review_duplicates.setEnabled(False)
        self.smart_summary.setText('Preview refreshed. Select Organize my files to regenerate smart suggestions.')
        try:
            self.plan = self.directed(preview(root, self.mode.currentData(), types=self.types(),
                                              rules=self.rules.list() if self.use_rules.isChecked() else ()))
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.plan = None
            self.error(exc)
        self.refresh()

    def types(self):
        value = self.type_filter.currentData()
        return (value,) if value else ()

    def load_choices(self):
        """List the file types and existing folders of the selected folder, keeping the current choice."""
        root = Path(self.selected_root) if self.selected_root else None
        chosen, folder = self.type_filter.currentData(), self.send_to.currentData()
        if root != self.choices_root:
            folder = None
        self.choices_root = root
        categories, extensions = Counter(), Counter()
        folders = ()
        if root is not None:
            try:
                for path in root.iterdir():
                    if not path.name.startswith('.') and not path.is_symlink() and path.is_file():
                        categories[classify(path)] += 1
                        if path.suffix[1:].isalnum():
                            extensions[path.suffix.lower()] += 1
                folders = folder_tree(root)
            except OSError:
                pass  # the analysis itself reports an unreadable folder
        self.type_filter.clear()
        self.type_filter.addItem('All types', '')
        for name in NAMES:
            if root is None or categories[name] or name == chosen:
                self.type_filter.addItem(f'{name} ({categories[name]})' if root else name, name)
        if chosen and chosen.startswith('.'):
            extensions.setdefault(chosen, 0)
        for name in sorted(extensions):
            self.type_filter.addItem(f'{name} ({extensions[name]})', name)
        self.type_filter.setCurrentIndex(max(0, self.type_filter.findData(chosen)))
        self.send_to.clear()
        self.send_to.addItem('Suggested folders', '')
        for name in folders:
            self.send_to.addItem(name, name)
        self.send_to.setCurrentIndex(max(0, self.send_to.findData(folder)))
        self.send_to.setEnabled(bool(self.types()))

    def directed(self, plan):
        """Apply the chosen existing folder to a fresh plan."""
        folder = self.send_to.currentData()
        return send_all(plan, folder) if folder and self.types() else plan

    def refilter(self):
        if self.smart_report is not None:
            self.plan = None
            self.smart_report = None
            self.smart_summary.setText('File type or folder changed. Select Organize my files to create a fresh plan.')
            self.refresh()
        else:
            self.reanalyze(0)

    def type_changed(self, *_):
        self.send_to.setEnabled(bool(self.types()))
        if not self.types():
            self.send_to.setCurrentIndex(0)
        self.refilter()

    def send_to_changed(self, *_):
        folder = self.send_to.currentData()
        if not folder or self.plan is None:
            self.refilter()
            return
        try:
            self.plan = send_all(self.plan, folder)
            self.refresh()
        except (OSError, ValueError) as exc:
            self.error(exc)

    def risky_moves(self, dispositions):
        return [m for m in (self.plan.moves if self.plan else ())
                if m.risk and m.status in ('ready', 'conflict') and m.source not in dispositions]

    def review_risky_moves(self):
        dispositions = (duplicate_actions(self.smart_report.duplicates, self.duplicate_decisions)
                        if self.smart_report else {})
        moves = self.risky_moves(dispositions)
        if not moves:
            return
        dialog = RiskDialog(moves, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.plan = allow_risk(self.plan, dialog.allowed())
            self.refresh()

    def redirect_selected(self):
        i = self.table.currentRow()
        if self.selected_move() is None:
            self.error('Select a file outside the staged duplicate groups.')
            return
        current = self.plan.moves[i].category
        folders = [name for name in folder_tree(self.plan.root) if name != current]
        name, ok = QInputDialog.getItem(self, 'Change destination',
            'Choose an existing folder or subfolder, or type a new one (e.g. Projects/Nautilus):',
            [current, *folders], 0, True)
        if ok:
            try:
                self.plan = change_destination(self.plan, i, name)
                self.refresh()
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.error(exc)

    def rename_selected(self):
        from .core import change_filename
        i = self.table.currentRow()
        if self.selected_move() is None:
            self.error('Select a file outside the staged duplicate groups.'); return
        m = self.plan.moves[i]
        if m.status not in ('ready','conflict'):
            self.error('Choose a ready or conflicting file.'); return
        stem, ok = QInputDialog.getText(self, 'Edit name', 'Filename without extension:', text=Path(m.name).stem)
        if ok:
            name = safe_name(m.source, stem)
            if name == m.source and stem != Path(m.source).stem:
                self.error('Invalid filename.'); return
            try:
                self.plan = change_filename(self.plan, i, name); self.refresh()
            except (OSError, ValueError) as exc:
                self.error(exc)

    def skip_selected(self):
        i = self.table.currentRow()
        if self.selected_move() is None:
            self.error('Select a file outside the staged duplicate groups.')
            return
        self.plan = skip_move(self.plan, i)
        self.refresh()

    def refresh(self):
        moves = self.plan.moves if self.plan else ()
        warnings = self.smart_report.warnings if self.plan and self.smart_report else ()
        self.analysis_details.setVisible(bool(warnings))
        if warnings:
            self.analysis_details.setText(f'View analysis notes ({len(warnings)})…')
        dispositions = (duplicate_actions(self.smart_report.duplicates, self.duplicate_decisions)
                        if self.plan and self.smart_report else {})
        group_count = len(self.smart_report.duplicates.groups) if self.plan and self.smart_report else 0
        self.review_duplicates.setText(f'Review duplicates ({group_count})…' if group_count else 'Review duplicates…')
        action_labels = {'Retain copy': 'Keep original in place', 'Review Folder': 'Move to Review Folder',
                         'Trash': 'Send to macOS Trash'}
        self.table.setRowCount(len(moves))
        self.results.setCurrentWidget(self.table if moves else self.empty_state)
        for i,m in enumerate(moves):
            disposition = dispositions.get(m.source)
            target = action_labels.get(disposition) or (f'{m.category}/{m.name}' if m.category else 'Keep in place')
            held = m.held and m.status == 'ready'
            values = (m.source, target,
                      'Duplicate choice' if disposition else 'Needs your OK' if held else STATUS_LABELS.get(m.status, m.status),
                      'Selected during duplicate review' if disposition else m.risk if held else m.explanation,
                      '' if disposition else m.reason)
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(i,j,item)
        self.table.setColumnHidden(4, not any(m.reason and m.source not in dispositions for m in moves))
        ready = sum(m.status == 'ready' and not m.held and m.source not in dispositions for m in moves)
        risky = self.risky_moves(dispositions)
        held = sum(m.held for m in risky)
        self.review_risks.setText(f'Review risky moves ({len(risky)})…' if risky else 'Review risky moves…')
        self.review_risks.setEnabled(bool(risky))
        self.review_risks.setVisible(bool(risky))
        conflicts = sum(m.status == 'conflict' and m.source not in dispositions for m in moves)
        review = sum(action == 'Review Folder' for action in dispositions.values())
        trash = sum(action == 'Trash' for action in dispositions.values())
        blocked = sum(m.status == 'blocked' and m.source not in dispositions for m in moves)
        self.resolve_all.setEnabled(bool(conflicts))
        self.resolve_all.setVisible(bool(conflicts))
        has_groups = bool(self.plan and self.smart_report and self.smart_report.duplicates.groups)
        self.review_duplicates.setEnabled(has_groups)
        self.review_duplicates.setVisible(has_groups)
        self.update_selected_actions()
        self.execute.setEnabled(bool(ready or review or trash) and not conflicts)
        self.sync_menus()
        if not self.plan:
            self.status.setText('No active preview. Select a test folder or run Organize my files.')
        if self.plan:
            skipped = sum(m.status == 'skipped' and m.source not in dispositions for m in moves)
            kept = sum(action == 'Retain copy' for action in dispositions.values())
            parts = [f'{ready} to organize']
            parts += [text for number, text in ((held, f'{held} risky, waiting for your OK'),
                                               (self.plan.filtered, f'{self.plan.filtered} of other types left out'),
                                               (kept, f'{count(kept, "copy", "copies")} kept in place'),
                                               (review, f'{review} to Review Folder'), (trash, f'{trash} to Trash'),
                                               (conflicts, count(conflicts, 'conflict')), (blocked, f'{blocked} blocked'),
                                               (skipped, f'{skipped} skipped'),
                                               (len(self.plan.skipped), f'{len(self.plan.skipped)} hidden/non-regular ignored')) if number]
            hint = ' Resolve conflicts before applying.' if conflicts else ''
            self.status.setText(' · '.join(parts) + '.' + hint)

    def selected_move(self):
        index = self.table.currentRow()
        if self.plan is None or not 0 <= index < len(self.plan.moves):
            return None
        move = self.plan.moves[index]
        if self.smart_report and move.source in duplicate_actions(
                self.smart_report.duplicates, self.duplicate_decisions):
            return None
        return move

    def update_selected_actions(self):
        move = self.selected_move()
        self.resolve.setEnabled(bool(move and move.status == 'conflict'))
        self.redirect.setEnabled(move is not None)
        self.remember.setEnabled(bool(self.smart_report and move and move.status == 'ready'))
        self.rename.setEnabled(bool(move and move.status in ('ready', 'conflict')))
        self.skip.setEnabled(bool(move and move.status != 'skipped'))
        self.sync_menus()

    def resolve_all_conflicts(self):
        if not self.plan or not confirm(self, 'Keep both', 'Propose unique names for all conflicting files? Review the resulting preview before applying.'):
            return
        try:
            updated = self.plan
            dispositions = (duplicate_actions(self.smart_report.duplicates, self.duplicate_decisions)
                            if self.smart_report else {})
            for i, move in enumerate(updated.moves):
                if move.status == 'conflict' and move.source not in dispositions:
                    updated = resolve_conflict(updated, i, 'rename')
            self.plan = updated
            self.refresh()
        except (OSError, ValueError) as exc:
            self.error(exc)

    def resolve_selected(self):
        i = self.table.currentRow()
        if self.selected_move() is None or self.plan.moves[i].status != 'conflict':
            self.error('Select a row marked conflict.')
            return
        choice, ok = QInputDialog.getItem(self, 'Resolve conflict', self.plan.moves[i].source,
                                             ['Skip file','Keep both (rename)'],0,False)
        if ok:
            try:
                self.plan = resolve_conflict(self.plan, i, 'skip' if choice == 'Skip file' else 'rename')
                self.refresh()
            except (OSError, ValueError, sqlite3.Error) as exc:
                self.error(exc)

    def apply_plan(self):
        if self.plan is None:
            return
        try:
            duplicates = self.smart_report.duplicates if self.smart_report else None
            approved = self.plan
            dispositions = {}
            if duplicates:
                approved = organization_plan(self.plan, duplicates, self.duplicate_decisions)
                dispositions = duplicate_actions(duplicates, self.duplicate_decisions)
            organized = sum(move.status == 'ready' and not move.held for move in approved.moves)
            held = sum(move.status == 'ready' and move.held for move in approved.moves)
            allowed = sum(move.status == 'ready' and move.risk_allowed for move in approved.moves)
            risky_copies = sum(move.risk != '' and dispositions.get(move.source) in ('Review Folder', 'Trash')
                               for move in self.plan.moves)
            renamed = sum(move.status == 'ready' and not move.held and move.source != move.name for move in approved.moves)
            review = sum(action == 'Review Folder' for action in dispositions.values())
            trash = sum(action == 'Trash' for action in dispositions.values())
            if not (organized or review or trash) or any(move.status == 'conflict' for move in approved.moves):
                return
        except ValueError as exc:
            self.error(exc)
            return
        summary = (f'Organize {count(organized, "file")} ({renamed} renamed), move {count(review, "copy", "copies")} '
                   f'to the Review Folder, and send {count(trash, "copy", "copies")} to Trash?')
        if held:
            summary += f'\n\n{count(held, "risky file")} will stay in place. Use Review risky moves to change that.'
        if allowed:
            summary += f'\n\nYou allowed {count(allowed, "risky move")}.'
        if risky_copies:
            summary += f'\n\nCareful: {count(risky_copies, "duplicate copy", "duplicate copies")} you chose to move could be needed by an app or project.'
        if review:
            summary += '\n\nReview Folder copies can be restored from History / Undo.'
        if trash:
            summary += '\n\nRestore Trash copies through macOS Trash.'
        if not confirm(self, 'Confirm changes', summary):
            return
        try:
            worker = ApplyWorker(self.plan, self.history, duplicates, self.duplicate_decisions, self)
            progress = ApplyProgress(worker, self)
            QTimer.singleShot(0, worker.start)
            progress.exec()
            worker.wait()
            if worker.error:
                raise ValueError(worker.error)
            batch, issues = worker.batch, worker.issues
            worker.deleteLater()
            learning_note = ''
            try:
                self.learning.record(approved, batch)
                if self.learning.suggestions(self.plan.root, self.rules.list()) and not self.memory.context(str(self.plan.root)):
                    learning_note = ' A learned pattern is ready to review in My preferences.'
            except Exception:
                learning_note = ' Learning could not be saved; file history is unaffected.'
            self.smart_report = None
            self.review_duplicates.setEnabled(False)
            self.smart_summary.setText('Changes applied. Run a new analysis to review remaining files.' + learning_note)
            rows = self.history.rows(batch)
            self.plan = None
            self.refresh()
            moved = sum(r['state']=='moved' for r in rows)
            trashed = sum(r['state'] == 'trashed' for r in rows)
            failures = [f'{r["source"]}: {r["detail"]}' for r in rows if r['state'] not in ('moved', 'trashed')]
            notes = '\n'.join((*issues, *failures))
            QMessageBox.information(self, 'Results', f'{moved} moved, {trashed} sent to Trash.\n{notes}')
        except Exception as exc:
            self.plan = None
            self.smart_report = None
            self.smart_summary.setText('Operation stopped. Check History before running a new analysis.')
            self.refresh()
            self.error(f'{exc}\nCheck history before retrying.')

    def history_dialog(self):
        try:
            recover(self.history)
            rows = self.history.rows()
        except sqlite3.Error as exc:
            self.error(f'Could not read history: {exc}')
            return
        batches = {}
        for row in rows:
            batches.setdefault(row['batch'], []).append(row)
        if not batches:
            QMessageBox.information(self, 'History', 'No operations recorded.')
            return
        choices = [f'{local_time(items[0]["created"])} · {items[0]["root"]} · {batch[:10]} · {count(len(items), "operation")}'
                   for batch, items in batches.items()]
        choice, ok = QInputDialog.getItem(self, 'History', 'Select a batch to inspect:', choices, 0, False)
        if not ok:
            return
        batch = list(batches)[choices.index(choice)]
        items = batches[batch]
        eligible = sum(row['state'] in ('moved', 'undo_failed') for row in items)
        trashed = sum(row['state'] == 'trashed' for row in items)
        pending = sum(row['state'] in ('pending', 'undo_pending', 'trash_pending', 'trash_uncertain')
                      for row in items)

        dialog = QMessageBox(self)
        dialog.setWindowTitle('History / Undo')
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f'{eligible} eligible for Undo · {trashed} in macOS Trash · {pending} need inspection')
        notes = []
        if eligible:
            notes.append('Undo attempts to return eligible files to their original paths and removes folders this batch created if they end up empty.')
        if trashed:
            notes.append('Restore trashed files from macOS Trash.')
        if pending:
            notes.append('Inspect both paths for interrupted operations that are still uncertain.')
        dialog.setInformativeText(' '.join(notes) or 'There are no moves to restore in this batch.')
        dialog.setDetailedText('\n'.join(f'{row["state"].replace("_", " ")}: {row["source"]} → '
                                        f'{row["category"]}/{row["name"]} {row["detail"]}' for row in items))
        close = dialog.addButton(QMessageBox.StandardButton.Close)
        undo_button = dialog.addButton('Undo eligible moves', QMessageBox.ButtonRole.ActionRole) if eligible else None
        dialog.setDefaultButton(close)
        dialog.exec()
        if undo_button is None or dialog.clickedButton() != undo_button:
            return
        try:
            results = undo(batch, self.history)
            self.smart_report = None
            self.smart_summary.setText('Undo finished. Review the results before running a new analysis.')
            self.plan = None
            self.refresh()
            lines = [f'{row["state"].replace("_", " ")}: {row["source"]} {row["detail"]}' for row in results]
            folders = folder_summary(self.history.directories(batch))
            if folders:
                lines += ['', folders]
            QMessageBox.information(self, 'Undo results', '\n'.join(lines))
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.plan = None
            self.smart_report = None
            self.smart_summary.setText('Undo stopped. Check History before running a new analysis.')
            self.refresh()
            self.error(exc)


def enable_keyboard_navigation(app):
    """Let Tab reach buttons and menus even when macOS limits it to text and lists."""
    app.styleHints().setTabFocusBehavior(Qt.TabFocusBehavior.TabFocusAllControls)


def run(db, *, folder=None):
    root = root_path(folder) if folder is not None else None
    if root is not None:
        check_database_location(root, db)
    app = QApplication([])
    icon = Path(__file__).resolve().parents[1] / 'packaging/macos/FolderPilot.icns'
    if icon.is_file():  # running from source; the packaged app brings its own icon
        app.setWindowIcon(QIcon(str(icon)))
    enable_keyboard_navigation(app)
    window = Window(db)
    window.show()
    if root is not None:
        window.selected_root = str(root)
        QTimer.singleShot(0, window.organize_smart)
    return app.exec()
