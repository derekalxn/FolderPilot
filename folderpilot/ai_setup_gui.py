"""Guided setup runs local API requests outside the Qt main thread."""
from threading import Event

from PySide6.QtCore import QThread, QTimer, QUrl, Signal, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout,
)

from .dialogs import confirm
from .ai_setup import (
    PROFILES, hardware, local_models, macos_app_installed, open_macos_app,
    pull_model, recommend, test_model,
)
from .duplicates import ScanCancelled


class SetupWorker(QThread):
    update = Signal(str, int)

    def __init__(self, *, model=None, download_mode='installed', launch=False, parent=None):
        super().__init__(parent)
        self.model = model
        self.download_mode = download_mode
        self.launch = launch
        self.cancelled = Event()
        self.models = None
        self.success = False
        self.error = ''

    def _find_models(self):
        self.update.emit('Checking local Ollama…', -1)
        try:
            return local_models(timeout=2)
        except RuntimeError:
            if not self.launch:
                raise
        self.update.emit('Opening Ollama…', -1)
        open_macos_app()
        for _ in range(12):
            if self.cancelled.wait(0.5):
                raise ScanCancelled('Setup cancelled.')
            try:
                return local_models(timeout=1)
            except RuntimeError:
                continue
        raise RuntimeError('Ollama has not started listening yet. Finish setup in Ollama, then refresh.')

    def run(self):
        try:
            self.models = self._find_models()
            if self.cancelled.is_set():
                raise ScanCancelled('Setup cancelled.')
            if self.model is None:
                self.success = True
                return
            if self.model not in self.models and self.download_mode == 'installed':
                raise ValueError('Model is missing. Choose an installed model or authorize a download.')
            if self.download_mode == 'update' or self.model not in self.models:
                pull_model(
                    self.model, confirmed=True, progress=self.update.emit,
                    cancelled=self.cancelled.is_set,
                )
                self.models = local_models()
            if self.cancelled.is_set():
                raise ScanCancelled('Setup cancelled.')
            self.update.emit('Testing with a fictitious example…', -1)
            test_model(self.model)
            self.success = not self.cancelled.is_set()
        except Exception as exc:
            self.error = str(exc) if not self.cancelled.is_set() else 'Setup cancelled.'


class SetupDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Set up local intelligence')
        self.resize(610, 430)
        self.worker = None
        self.selected_model = ''
        self.info = hardware()
        self.recommended_model = recommend(self.info).model

        layout = QVBoxLayout(self)
        ram = f'{self.info.ram_gib:.1f} GiB RAM' if self.info.ram_gib is not None else 'RAM unknown'
        disk = f'{self.info.free_gb:.1f} GB free' if self.info.free_gb is not None else 'Free space unknown'
        info = QLabel(f'{self.info.architecture} · {ram} · {disk}\nEstimated model location: {self.info.storage_path}')
        info.setTextFormat(Qt.TextFormat.PlainText)
        info.setWordWrap(True)
        layout.addWidget(info)

        intro = QLabel('Local organization works without AI. For AI, install Ollama separately and disable its cloud features. The setup test sends a fictitious example only.')
        intro.setWordWrap(True)
        layout.addWidget(intro)

        runtime_buttons = QHBoxLayout()
        self.get_runtime = QPushButton('Get Ollama')
        self.get_runtime.clicked.connect(lambda: QDesktopServices.openUrl(QUrl('https://ollama.com/download/mac')))
        runtime_buttons.addWidget(self.get_runtime)
        self.local_help = QPushButton('Local-only setup help')
        self.local_help.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl('https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features'))
        )
        runtime_buttons.addWidget(self.local_help)
        self.refresh = QPushButton('Refresh')
        self.refresh.clicked.connect(self.discover)
        runtime_buttons.addWidget(self.refresh)
        self.open_runtime = QPushButton('Open Ollama')
        self.open_runtime.setVisible(macos_app_installed())
        self.open_runtime.clicked.connect(lambda: self.discover(launch=True))
        runtime_buttons.addWidget(self.open_runtime)
        layout.addLayout(runtime_buttons)

        form = QFormLayout()
        self.choice = QComboBox()
        self._show_models((), self.recommended_model)
        form.addRow('&Model', self.choice)
        self.download = QComboBox()
        self.download.addItem('Use installed model', 'installed')
        self.download.addItem('Download if missing', 'missing')
        self.download.addItem('Download or update selected model', 'update')
        form.addRow('&Download', self.download)
        layout.addLayout(form)

        self.consent = QCheckBox('I disabled Ollama cloud features and allow local file analysis.')
        layout.addWidget(self.consent)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.start = QPushButton('Test and enable AI')
        self.start.clicked.connect(self.begin)
        self.cancel = QPushButton('Close')
        self.cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.start)
        layout.addLayout(buttons)
        QTimer.singleShot(0, self.discover)

    def _show_models(self, installed, selected):
        self.choice.clear()
        for profile in PROFILES:
            availability = ' · Installed' if profile.model in installed else f' · up to {profile.gb} GB'
            self.choice.addItem(f'{profile.label} — {profile.model}{availability}', profile.model)
        suggested = {profile.model for profile in PROFILES}
        for name in sorted(set(installed) - suggested):
            self.choice.addItem(f'{name} · Installed', name)
        index = self.choice.findData(selected)
        self.choice.setCurrentIndex(index if index >= 0 else self.choice.findData(self.recommended_model))

    def discover(self, *, launch=False):
        if self.worker is None:
            self._start_worker(launch=launch)

    def begin(self):
        if self.worker is not None:
            return
        if not self.consent.isChecked():
            self.status.setText('Confirm local-only setup and consent before enabling AI.')
            return
        model = self.choice.currentData()
        mode = self.download.currentData()
        profile = next((profile for profile in PROFILES if profile.model == model), None)
        if mode != 'installed' and profile is None:
            self.status.setText('Use the installed model. Setup can download and update only the three listed Qwen profiles.')
            return
        if profile and (self.info.ram_gib is None or self.info.ram_gib < profile.ram_gib):
            if not confirm(
                self, 'Model memory', f'The provisional RAM target for this model is {profile.ram_gib} GiB. Test it anyway?',
            ):
                return
        self._start_worker(model=model, download_mode=mode)

    def _start_worker(self, **options):
        self.worker = SetupWorker(parent=self, **options)
        self.worker.update.connect(self.on_update)
        self.worker.finished.connect(self.complete)
        self._set_busy(True)
        self.worker.start()

    def _set_busy(self, busy):
        for widget in (self.choice, self.download, self.consent, self.start, self.refresh, self.open_runtime):
            widget.setEnabled(not busy)
        self.progress.setVisible(busy)
        self.cancel.setText('Cancel' if busy else 'Close')
        self.cancel.setEnabled(True)

    def on_update(self, status, percent):
        if self.worker is None or self.worker.cancelled.is_set():
            return
        self.status.setText(status + (' (current download layer)' if percent >= 0 else ''))
        self.progress.setRange(0, 100 if percent >= 0 else 0)
        if percent >= 0:
            self.progress.setValue(percent)

    def complete(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        self._set_busy(False)
        if worker.cancelled.is_set():
            self.status.setText('Setup cancelled.')
            return
        if worker.models is not None:
            self._show_models(worker.models, self.choice.currentData())
        if worker.success and worker.model:
            self.selected_model = worker.model
            self.accept()
        elif worker.success:
            count = len(worker.models)
            if count:
                self.status.setText(f'Local Ollama is available. Installed models found: {count}.')
            else:
                self.status.setText('Local Ollama is available. Choose a model and allow its download to continue.')
        else:
            self.status.setText(worker.error or 'Setup could not finish.')

    def reject(self):
        if self.worker is not None:
            self.worker.cancelled.set()
            self.status.setText('Cancelling after the current network read or model test…')
            self.cancel.setEnabled(False)
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
